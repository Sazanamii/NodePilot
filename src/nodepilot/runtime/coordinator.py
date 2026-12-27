"""RuntimeCoordinator interface. See docs/runtime.md for ownership and acceptance criteria."""
from typing import Protocol

from .contracts import Action, Decision, Outcome, Task


class RuntimeCoordinator(Protocol):
    def before(self, task: Task, action: Action) -> Decision: ...

    def after(self, task: Task, action: Action, decision: Decision, outcome: Outcome) -> None: ...
