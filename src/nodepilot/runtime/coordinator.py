"""RuntimeCoordinator interface. See docs/runtime.md for ownership and acceptance criteria."""

from typing import Protocol

from .budget import BudgetLedger
from .config import RuntimeSettings
from .contracts import Action, Decision, Outcome, Task
from .policy import Policy
from .stopping import HistoryStopPolicy


class RuntimeCoordinator(Protocol):
    def before(self, task: Task, action: Action) -> Decision: ...

    def after(self, task: Task, action: Action, decision: Decision, outcome: Outcome) -> None: ...


class Coordinator:
    def __init__(self, settings: RuntimeSettings, policy: Policy, ledger: BudgetLedger | None):
        self.settings = settings
        self.policy = policy
        self.ledger = ledger
        self.stopping = HistoryStopPolicy(settings.stopping)
        if settings.rollout == "enforce" and ledger is None:
            raise ValueError("enforcement requires a ledger")

    def before(self, task: Task, action: Action, history: tuple[Outcome, ...] | None = None) -> Decision:
        if self.settings.rollout == "off":
            return Decision(status="allow", reason="off")
        proposal = self.policy.evaluate(task, action)
        if proposal.status == "allow" and action.origin == "automatic":
            if history is None and self.ledger is not None:
                history = self.ledger.outcomes(task.task_id)
            proposal = self.stopping.evaluate(task, history or ())
        if self.settings.rollout == "observe":
            return Decision(status="allow", reason=f"observe:{proposal.status}:{proposal.reason}")
        if proposal.status != "allow":
            return proposal
        return self.ledger.reserve(task, action)

    def after(self, task: Task, action: Action, decision: Decision, outcome: Outcome) -> None:
        if decision.status == "allow" and decision.reservation_id:
            self.ledger.settle(decision.reservation_id, outcome)
