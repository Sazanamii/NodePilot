"""Telemetry interface. See docs/runtime.md for ownership and acceptance criteria."""
from typing import Protocol

from .contracts import Event


class Telemetry(Protocol):
    def record(self, event: Event) -> None: ...

    def summarize(self, task_id: str) -> dict: ...
