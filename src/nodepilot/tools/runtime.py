"""Optional stdio MCP adapter. Tool signatures and registrations stay unchanged."""

import hashlib
import inspect
import json
import math
import os
import sqlite3
import time
import uuid
from collections import OrderedDict
from functools import partial, wraps
from pathlib import Path

import anyio
from mcp.server.fastmcp import FastMCP
from pydantic import TypeAdapter

from ..runtime.budget import SQLiteLedger
from ..runtime.cache import ScopedReadCache
from ..runtime.context import TaskContextFormatter
from ..runtime.contracts import Action, Event, Outcome, Settlement, Task
from ..runtime.coordinator import Coordinator
from ..runtime.hooks import current_call
from ..runtime.policy import RuntimePolicy
from ..runtime.telemetry import SQLiteTelemetry
from ..workflow.errors import WorkflowError
from ..workflow.lora_training.templates import training_steps

READS = {
    "get_comfyui_workflow",
    "get_comfyui_node_schema",
    "search_comfyui_nodes",
    "get_comfyui_batch_status",
    "get_comfyui_job",
    "inspect_comfyui_images",
}
ALWAYS = {"submit_comfyui_workflow", "start_lora_training"}
EXECUTE = {
    "experiment_comfyui_workflow",
    "probe_comfyui_workflow",
    "batch_generate_comfyui",
    "retry_failed_generations",
    "optimize_comfyui_workflow",
}
JSON = TypeAdapter(object)


def encode(value):
    return JSON.dump_json(value, fallback=str).decode()


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def outcome_for(data):
    jobs = data.get("jobs") or data.get("rounds") or []
    jobs = [j for j in jobs if isinstance(j, dict)] if isinstance(jobs, list) else []
    ids = [data.get("prompt_id")] + [j.get("prompt_id") for j in jobs]
    status = data.get("status", data.get("state"))
    goal_met = status in ("accepted",) or data.get("goal_met") is True
    if status in ("unknown", "timeout", "interrupted") or any(
        j.get("state") == "unknown" for j in jobs
    ):
        state = "unknown"
    elif status in ("cancelled", "disabled", "preview", "client_required"):
        state = "cancelled"
    elif status in ("no_improvement", "repeated_workflow"):
        state = "no_improvement"
    elif (
        status
        in (
            "failed",
            "error",
            "blocked",
            "partial",
            "rejected",
            "stale",
            "no_output",
            "comparison_required",
            "submission_failed",
            "sampling_failed",
            "job_failed",
        )
        or data.get("submitted") is False
    ):
        state = "failed"
    else:
        state = "success"
    errors = data.get("errors")
    codes = sorted(
        ":".join(str(error.get(k, "")) for k in ("node_id", "field", "code"))
        for error in errors
        if isinstance(error, dict)
    ) if isinstance(errors, list) else []
    fingerprint = digest("\n".join(codes)) if codes else None
    if fingerprint is None and isinstance(data.get("reason"), str) and data["reason"]:
        fingerprint = digest(data["reason"])
    revision = data.get("revision")
    if not isinstance(revision, str):
        best = data.get("best")
        revision = best.get("revision") if isinstance(best, dict) else None
    return Outcome(
        state=state,
        prompt_ids=tuple(dict.fromkeys(i for i in ids if isinstance(i, str) and i)),
        workflow_revision=revision if isinstance(revision, str) else None,
        repair_fingerprint=data.get("repair_fingerprint")
        if isinstance(data.get("repair_fingerprint"), str)
        else None,
        goal_met=goal_met,
        error_fingerprint=fingerprint if state == "failed" else None,
        batch_id=data.get("batch_id") if isinstance(data.get("batch_id"), str) else None,
        job_id=data.get("job_id") if isinstance(data.get("job_id"), str) else None,
    )


TERMINAL_STATES = {"success", "error", "interrupted", "cancelled", "rejected"}


def confirmation(tool, data):
    """Map a terminal read result to an Outcome with its external business IDs."""
    if not isinstance(data, dict):
        return None
    if tool in ("get_comfyui_job", "wait_comfyui_job"):
        prompt_id, state = data.get("prompt_id"), data.get("state")
        if not isinstance(prompt_id, str) or not prompt_id or state not in TERMINAL_STATES:
            return None
        mapped = "success" if state == "success" else "cancelled" if state == "cancelled" else "failed"
        return Outcome(state=mapped, prompt_ids=(prompt_id,))
    if tool == "get_comfyui_batch_status":
        batch_id, jobs = data.get("batch_id"), data.get("jobs")
        if not isinstance(batch_id, str) or not batch_id or not isinstance(jobs, list) or not jobs:
            return None
        if data.get("untracked", 0) not in (0, None):
            return None
        states = [job.get("state") if isinstance(job, dict) else None for job in jobs]
        if any(state not in TERMINAL_STATES for state in states):
            return None
        if all(state == "success" for state in states):
            state = "success"
        elif all(state == "cancelled" for state in states):
            state = "cancelled"
        else:
            state = "failed"
        prompt_ids = tuple(
            job["prompt_id"] for job in jobs if isinstance(job.get("prompt_id"), str)
        )
        return Outcome(state=state, batch_id=batch_id, prompt_ids=prompt_ids)
    if tool == "get_lora_job":
        job_id, state = data.get("job_id"), data.get("state")
        if not isinstance(job_id, str) or state not in ("success", "error", "cancelled"):
            return None
        mapped = "success" if state == "success" else "cancelled" if state == "cancelled" else "failed"
        return Outcome(state=mapped, job_id=job_id)
    return None


class Call:
    def __init__(self, runtime, tool, args, meta):
        self.runtime = runtime
        self.tool = tool
        self.args = args
        self.llm = self.images = 0
        self.hit = False
        self.would_block = False
        self.started = time.monotonic()
        self.task_key = str(meta.get("task_id") or uuid.uuid4())
        self.task = Task(
            task_id=digest(self.task_key),
            mode=runtime.settings.default_mode,
            build_only=meta.get("build_only") is True,
        )
        self.accepted = meta.get("accepted")
        self.raw_action_id = str(meta.get("action_id") or uuid.uuid4())
        self.action_id = digest(self.raw_action_id)
        payload = encode(dict(sorted(args.items())))
        self.input_chars = len(payload)
        self.fingerprint = digest(json.dumps(json.loads(payload), sort_keys=True))

    def reserve(self, step, cost):
        action = Action(
            action_id=f"{self.action_id}:{step}",
            tool=self.tool,
            arguments_fingerprint=self.fingerprint,
            origin="requested",
            cost=cost,
        )
        decision = self.runtime.coordinator.before(self.task, action)
        if decision.reason.startswith(("observe:deny:", "observe:pending:", "observe:stop:")):
            self.would_block = True
        if decision.status != "allow":
            previous = self.runtime.ledger.receipt(self.task.task_id, action.action_id)
            recovery = previous.outcome.model_dump(exclude_none=True) if previous else {}
            raise WorkflowError(
                encode(dict(status=decision.status, reason=decision.reason, recovery=recovery))
            )
        return action, decision

    def begin(self):
        if self.tool not in ALWAYS and not (self.tool in EXECUTE and self.args.get("execute")):
            return None
        cost = {}
        if self.tool == "experiment_comfyui_workflow":
            cost["variants"] = math.prod(map(len, self.args["axes"].values()))
        elif self.tool == "start_lora_training":
            try:
                cost["training_steps"] = training_steps(self.args["template"])
            except (OSError, ValueError):
                self.would_block = True
                if self.runtime.settings.rollout == "enforce":
                    raise WorkflowError("pending: training_steps_unknown")
        elif self.tool == "probe_comfyui_workflow":
            cost["probe_runs"] = 1
            limit = self.runtime.settings.modes[self.task.mode].max_probe_nodes
            if len(self.args.get("node_ids") or []) > limit:
                self.would_block = True
                if self.runtime.settings.rollout == "enforce":
                    raise WorkflowError(
                        encode(dict(status="deny", reason="over_limit:probe_nodes", recovery={}))
                    )
        if self.tool == "optimize_comfyui_workflow" and self.args.get("use_vision"):
            # Do not authorize an unbounded number of output images from a custom graph.
            limits = self.runtime.settings.modes[self.task.mode]
            if (
                self.args.get("max_rounds", 1) > 1
                or not limits.max_vision_reviews
                or not limits.max_llm_decisions
            ):
                self.would_block = True
                if self.runtime.settings.rollout == "enforce":
                    raise WorkflowError("pending: review budget or GPU/image bounds required")
        return self.reserve("execute", cost)

    def finish(self, reserved, data, outcome):
        if not reserved:
            return
        action, decision = reserved
        if not decision.reservation_id:
            return
        actual = action.cost.copy()
        if data.get("status") in ("blocked", "preview", "disabled", "client_required"):
            actual.clear()
        elif "variants" in actual:
            actual["variants"] = sum(bool(job.get("prompt_id")) for job in data.get("jobs", []))
        count = (data.get("queued_rounds") or 0) * data.get("batch_size", 1)
        self.runtime.ledger.reconcile(
            decision.reservation_id,
            Settlement(outcome=outcome, actual=actual, submitted_images=count),
        )

    def cache_key(self, store=False):
        if self.runtime.settings.rollout != "enforce":
            return ""
        source_type = self.runtime.cache.SOURCES.get(self.tool)
        if not source_type or not getattr(self.runtime.settings.cache, source_type):
            return ""
        if self.tool == "get_comfyui_workflow":
            path = self.args["workflow_path"]
        elif self.tool == "get_comfyui_node_schema":
            path = self.args.get("object_info_path") or ".nodepilot/object-info.json"
        else:
            return ""
        try:
            source = Path(path).expanduser().resolve()
            with source.open("rb") as stream:
                version = hashlib.file_digest(stream, "sha256").hexdigest()
        except OSError:
            return ""
        arguments = self.args
        if store:
            arguments = {k: v for k, v in arguments.items() if k != "refresh"}
        return self.runtime.cache.key(self.task, self.tool, arguments, str(source) + version)

    def record(self, data, state):
        if not self.runtime.settings.telemetry.enabled:
            return
        try:
            self.runtime.stats.record(
                Event(
                    task_id=self.task_key,
                    action_id=self.raw_action_id,
                    tool=self.tool,
                    elapsed_ms=int((time.monotonic() - self.started) * 1000),
                    state=state,
                    input_chars=self.input_chars,
                    output_chars=len(encode(data)),
                    cache_hit=self.hit,
                    would_block=self.would_block,
                    llm_decisions=self.llm,
                    vision_reviews=self.images,
                    requested_images=data.get("requested_images", 0)
                    if self.tool == "batch_generate_comfyui" and self.args.get("execute")
                    else 0,
                    accepted=self.accepted,
                )
            )
            if self.accepted is not None:
                # Updates an earlier identical action row after approval.
                self.runtime.stats.feedback(self.task_key, self.raw_action_id, self.accepted)
        except (OSError, sqlite3.Error, ValueError, TypeError):
            # Optional diagnostics must never turn a successful submit into a retry.
            pass


class RuntimeMCP(FastMCP):
    """Single local stdio workspace per process. Use plain FastMCP for off."""

    def __init__(self, settings, root: Path):
        super().__init__("nodepilot")
        self.settings = settings
        self.names = set()
        self.ledger = (
            SQLiteLedger(root / "ledger.db", settings) if settings.rollout == "enforce" else None
        )
        self.stats = SQLiteTelemetry(root / "metrics.db", settings.telemetry)
        self.cache = ScopedReadCache(
            settings.cache, str(root.resolve()), os.getenv("COMFYUI_URL") or "local"
        )
        self.views = OrderedDict()

    def ready(self):
        self.coordinator = Coordinator(
            self.settings, RuntimePolicy(self.settings, tuple(self.names)), self.ledger
        )

    def confirm(self, task_id, tool, data):
        if self.ledger is None:
            return
        outcome = confirmation(tool, data)
        if outcome is None:
            return
        try:
            self.ledger.reconcile_unknown(task_id, outcome)
        except (sqlite3.Error, ValueError):
            # Reconciliation is advisory; a read result must still be returned.
            pass

    def metadata(self):
        try:
            meta = self.get_context().request_context.meta
        except (ValueError, LookupError):
            return {}
        options = getattr(meta, "nodepilot", None)
        if not isinstance(options, dict):
            return {}
        if self.settings.rollout == "observe":
            return {
                k: v
                for k, v in options.items()
                if k in ("task_id", "action_id", "build_only", "accepted")
            }
        for field in ("task_id", "action_id"):
            if field in options and (
                not isinstance(options[field], str) or not options[field].strip()
            ):
                raise WorkflowError(f"Invalid runtime {field}")
        if "action_id" in options and "task_id" not in options:
            raise WorkflowError("action_id requires task_id")
        for field in ("build_only", "accepted"):
            if field in options and type(options[field]) is not bool:
                raise WorkflowError(f"{field} must be a boolean")
        return options

    def formatter(self, call):
        key = (call.task.task_id, call.tool)
        if key not in self.views:
            if len(self.views) >= 16:
                self.views.popitem(last=False)
            self.views[key] = TaskContextFormatter(self.settings.context)
        self.views.move_to_end(key)
        return self.views[key]

    def add_tool(self, fn, name=None, **options):
        tool = name or fn.__name__
        self.names.add(tool)
        signature = inspect.signature(fn)

        @wraps(fn)
        async def run(*args, **kwargs):
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            params = {k: v for k, v in bound.arguments.items() if k != "ctx"}
            meta = self.metadata()
            call = Call(self, tool, params, meta)
            token = current_call.set(call)
            data, state, reserved = {}, "failed", None
            try:
                compact = (
                    self.settings.rollout == "enforce"
                    and tool in READS
                    and meta.get("task_id")
                    and ("detail" in meta or "detail_ref" in meta)
                )
                if compact and "detail_ref" in meta:
                    data = self.formatter(call).page(
                        meta["detail_ref"], meta.get("path", ()), meta.get("offset", 0)
                    )
                    state = "success"
                    return data
                key = call.cache_key()
                cached = self.cache.get(key) if key else None
                if cached is not None:
                    data, call.hit = cached, True
                else:
                    reserved = call.begin()
                    store_key = key or call.cache_key(store=True)
                    try:
                        if inspect.iscoroutinefunction(fn):
                            data = await fn(*args, **kwargs)
                        else:
                            data = await anyio.to_thread.run_sync(partial(fn, *args, **kwargs))
                            if inspect.isawaitable(data):
                                data = await data
                    except BaseException:
                        call.finish(reserved, {}, Outcome(state="unknown"))
                        raise
                    if not isinstance(data, dict):
                        state = "success"
                        return data
                    if reserved:
                        outcome = outcome_for(data)
                        call.finish(reserved, data, outcome)
                    if store_key and store_key == call.cache_key(store=True):
                        self.cache.put(store_key, data, 60)
                if isinstance(data, dict):
                    self.confirm(call.task.task_id, tool, data)
                if reserved:
                    state = outcome.state
                else:
                    state = (
                        "failed"
                        if data.get("status") in ("failed", "sampling_failed", "blocked")
                        else "success"
                    )
                if compact:
                    data = self.formatter(call).format_result(tool, data, meta["detail"])
                return data
            finally:
                current_call.reset(token)
                call.record(data if isinstance(data, dict) else {}, state)

        return super().add_tool(run, name=name, **options)
