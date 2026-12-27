"""BudgetLedger interface. See docs/runtime.md for ownership and acceptance criteria."""
from typing import Protocol

from .contracts import Action, Decision, Outcome, Task


class BudgetLedger(Protocol):
    def reserve(self, task: Task, action: Action) -> Decision: ...

    def settle(self, reservation_id: str, outcome: Outcome) -> None: ...

    def remaining(self, task_id: str) -> dict[str, int]: ...
