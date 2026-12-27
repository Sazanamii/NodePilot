"""StopPolicy interface. See docs/runtime.md for ownership and acceptance criteria."""
from typing import Protocol

from .contracts import Decision, Outcome, Task


class StopPolicy(Protocol):
    def evaluate(self, task: Task, history: tuple[Outcome, ...]) -> Decision: ...
