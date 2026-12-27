"""ReadCache interface. See docs/runtime.md for ownership and acceptance criteria."""
from typing import Protocol

from .contracts import Task


class ReadCache(Protocol):
    def key(self, task: Task, tool: str, arguments: dict, source_version: str) -> str: ...

    def get(self, key: str) -> dict | None: ...

    def put(self, key: str, result: dict, ttl_seconds: int) -> None: ...

    def invalidate(self, key: str) -> None: ...
