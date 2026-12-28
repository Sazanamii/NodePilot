"""Optional stdio MCP adapter. Tool signatures and registrations stay unchanged."""

import inspect
import json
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
from ..runtime.contracts import Event, Task
from ..runtime.coordinator import Coordinator
from ..runtime.execution.lifecycle import Execution
from ..runtime.execution.timing import GpuMeter, total_duration
from ..runtime.execution.outcomes import confirmation, digest, outcome_for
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
JSON = TypeAdapter(object)


def encode(value):
    return JSON.dump_json(value, fallback=str).decode()


class Call(Execution):
    def __init__(self, runtime, tool, args, meta):
        self.llm = self.images = 0
        self.hit = False
        self.started = time.monotonic()
        self.task_key = str(meta.get("task_id") or uuid.uuid4())
        task = Task(
            task_id=digest(self.task_key),
            mode=runtime.settings.default_mode,
            workflow_revision=args.get("base_hash"),
            build_only=meta.get("build_only") is True,
        )
        self.accepted = meta.get("accepted")
        self.raw_action_id = str(meta.get("action_id") or uuid.uuid4())
        payload = encode(dict(sorted(args.items())))
        self.input_chars = len(payload)
        super().__init__(
            runtime,
            task,
            tool,
            args,
            digest(self.raw_action_id),
            digest(json.dumps(json.loads(payload), sort_keys=True)),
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
            version = self.runtime.cache.file_version(
                source, refresh=not store and self.args.get("refresh", False)
            )
            if not version:
                return ""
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

    def __init__(self, settings, root: Path, *, gpu_meter: GpuMeter | None = None,
                 instructions: str | None = None):
        from .discovery import INSTRUCTIONS

        super().__init__("nodepilot", instructions=instructions or INSTRUCTIONS)
        self.settings = settings
        self.gpu_meter = gpu_meter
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
            elapsed = total_duration(data)
            gpu = self.gpu_meter.measured(outcome) if self.gpu_meter else None
            if elapsed is not None or gpu is not None:
                self.ledger.confirm_timing(task_id, outcome, elapsed, gpu)
        except (sqlite3.Error, ValueError, TypeError, ArithmeticError, OSError):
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
                cacheable = (
                    tool in ("get_comfyui_workflow", "get_comfyui_node_schema")
                    and self.settings.rollout == "enforce"
                )
                key = await anyio.to_thread.run_sync(call.cache_key) if cacheable else ""
                cached = self.cache.get(key) if key else None
                if cached is not None:
                    data, call.hit = cached, True
                else:
                    reserved = call.begin(training_steps)
                    store_key = key
                    if cacheable and not key:
                        store_key = await anyio.to_thread.run_sync(call.cache_key, True)
                    try:
                        if inspect.iscoroutinefunction(fn):
                            data = await fn(*args, **kwargs)
                        else:
                            data = await anyio.to_thread.run_sync(partial(fn, *args, **kwargs))
                            if inspect.isawaitable(data):
                                data = await data
                    except BaseException:
                        call.abort()
                        raise
                    if not isinstance(data, dict):
                        state = "success"
                        return data
                    if reserved:
                        outcome = outcome_for(data)
                        call.finish(reserved, data, outcome)
                    if store_key and store_key == await anyio.to_thread.run_sync(
                        call.cache_key, True
                    ):
                        self.cache.put(store_key, data, 60)
                if self.ledger is not None and confirmation(tool, data) is not None:
                    await anyio.to_thread.run_sync(self.confirm, call.task.task_id, tool, data)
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
