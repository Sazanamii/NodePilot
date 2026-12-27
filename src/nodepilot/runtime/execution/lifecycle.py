"""Reserve before execution. Only attempted submissions may be uncertain."""

import json

from ..contracts import Action, Outcome, Settlement
from .cost import execution_cost


class Execution:
    def __init__(self, runtime, task, tool, args, action_id, fingerprint):
        self.runtime = runtime
        self.task = task
        self.tool = tool
        self.args = args
        self.action_id = action_id
        self.fingerprint = fingerprint
        self.reserved = None
        self.attempts = 0
        self.batch_id = self.job_id = None
        self.would_block = False

    def reserve(self, step, cost, origin="requested"):
        action = Action(
            action_id=f"{self.action_id}:{step}",
            tool=self.tool,
            arguments_fingerprint=self.fingerprint,
            origin=origin,
            parent_reservation=self.reserved[1].reservation_id if self.reserved else None,
            cost=cost,
        )
        history = None
        if origin == "automatic" and self.reserved and self.runtime.ledger:
            history = self.runtime.ledger.outcomes(
                self.task.task_id, exclude=self.reserved[1].reservation_id
            )
        decision = self.runtime.coordinator.before(self.task, action, history)
        if decision.reason.startswith(("observe:deny:", "observe:pending:", "observe:stop:")):
            self.would_block = True
        if decision.status != "allow":
            previous = self.runtime.ledger.receipt(self.task.task_id, action.action_id)
            recovery = previous.outcome.model_dump(exclude_none=True) if previous else {}
            raise RuntimeError(
                json.dumps(dict(status=decision.status, reason=decision.reason, recovery=recovery))
            )
        return action, decision

    def block(self, reason):
        self.would_block = True
        if self.runtime.settings.rollout == "enforce":
            raise RuntimeError(reason)

    def begin(self, steps):
        try:
            cost = execution_cost(self.tool, self.args, steps)
        except (OSError, ValueError):
            self.block("pending: training_steps_unknown")
            return None
        if cost is None:
            return None
        if self.runtime.gpu_meter is not None and self.runtime.ledger:
            estimate = self.runtime.gpu_meter.estimate(self.tool, self.args)
            if type(estimate) is not int or estimate <= 0:
                self.block("pending: gpu_estimate_unknown")
            cost["gpu_seconds"] = estimate
        if cost.get("probe_runs"):
            limit = self.runtime.settings.modes[self.task.mode].max_probe_nodes
            if len(self.args.get("node_ids") or []) > limit:
                self.block("over_limit:probe_nodes")
        if self.tool == "optimize_comfyui_workflow" and self.runtime.ledger:
            previous = self.runtime.ledger.outcomes(self.task.task_id)
            stop = self.runtime.coordinator.stopping.evaluate(self.task, previous)
            if stop.status != "allow":
                self.block(stop.reason)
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
                    raise RuntimeError("pending: review budget or GPU/image bounds required")
        self.reserved = self.reserve("execute", cost)
        return self.reserved

    def finish(self, reserved, data, outcome):
        if not reserved:
            return
        action, decision = reserved
        if not decision.reservation_id:
            return
        actual = action.cost.copy()
        if not self.attempts and (
            data.get("status")
            in (
                "blocked",
                "preview",
                "disabled",
                "client_required",
                "needs_manual_probe",
                "needs_output",
                "needs_review",
                "preflight_failed",
            )
            or data.get("submitted") is False
        ):
            actual.clear()
        elif "variants" in actual:
            actual["variants"] = sum(bool(job.get("prompt_id")) for job in data.get("jobs", []))
        count = (data.get("queued_rounds") or 0) * data.get("batch_size", 1)
        self.runtime.ledger.reconcile(
            decision.reservation_id,
            Settlement(outcome=outcome, actual=actual, submitted_images=count),
        )

    def abort(self):
        if self.attempts:
            outcome = Outcome(state="unknown", batch_id=self.batch_id, job_id=self.job_id)
            self.finish(self.reserved, {}, outcome)
        else:
            self.finish(self.reserved, {"status": "preflight_failed"}, Outcome(state="failed"))
