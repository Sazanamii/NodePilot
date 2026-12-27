"""Policy interface. See docs/runtime.md for ownership and acceptance criteria."""
from typing import Protocol

from .contracts import Action, Decision, Mode, Task


class Policy(Protocol):
    def choose_mode(self, goal: str, requested: Mode | None = None) -> Mode: ...

    def evaluate(self, task: Task, action: Action) -> Decision: ...
