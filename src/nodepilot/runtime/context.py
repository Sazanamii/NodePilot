"""ContextFormatter interface. See docs/runtime.md for ownership and acceptance criteria."""
from typing import Protocol

from .contracts import Detail


class ContextFormatter(Protocol):
    def format_result(self, tool: str, result: dict, detail: Detail) -> dict: ...

    def workflow_view(self, graph: dict, level: int, node_id: str | None = None) -> dict: ...
