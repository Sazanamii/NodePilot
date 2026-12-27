"""ToolRouter interface. See docs/runtime.md for ownership and acceptance criteria."""
from typing import Protocol

from .contracts import Task


class ToolRouter(Protocol):
    def candidates(self, task: Task, goal: str, enabled: tuple[str, ...]) -> tuple[str, ...]: ...
