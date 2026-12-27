"""StopPolicy interface. See docs/runtime.md for ownership and acceptance criteria."""

from typing import Protocol

from .config import StopSettings
from .contracts import Decision, Outcome, Task


class StopPolicy(Protocol):
    def evaluate(self, task: Task, history: tuple[Outcome, ...]) -> Decision: ...


class HistoryStopPolicy:
    def __init__(self, settings: StopSettings):
        self.settings = settings

    def evaluate(self, task: Task, history: tuple[Outcome, ...]) -> Decision:
        # Caller supplies reconciled outcomes, one per logical action.
        if any(o.state == "unknown" for o in history):
            return Decision(status="pending", reason="reconcile_first")
        if history:
            last = history[-1]
            if last.state == "cancelled":
                return Decision(status="stop", reason="cancelled")
            if self.settings.stop_on_success and last.goal_met:
                return Decision(status="stop", reason="goal_met")
            if self.settings.stop_on_no_improvement and last.state == "no_improvement":
                return Decision(status="stop", reason="no_improvement")
            if (
                self.settings.stop_on_repeated_error
                and last.state == "failed"
                and last.error_fingerprint
                and last.workflow_revision == task.workflow_revision
                and any(
                    o.state == "failed"
                    and o.workflow_revision == last.workflow_revision
                    and o.repair_fingerprint == last.repair_fingerprint
                    and o.error_fingerprint == last.error_fingerprint
                    for o in history[:-1]
                )
            ):
                return Decision(status="stop", reason="repeated_error")
        return Decision(status="allow", reason="continue")
