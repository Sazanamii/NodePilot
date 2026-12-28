"""Compact MCP presentation: four visible entries over the same registered business tools."""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import ValidationError

from .catalog import ENTRY_TOOLS, ToolCatalog, error_payload

COMPACT_HINT = (
    " Compact tool mode: only nodepilot_start, nodepilot_search, nodepilot_describe and "
    "nodepilot_call are visible. Recommended business tool names must be invoked through "
    "nodepilot_call(name, arguments); load one definition with nodepilot_describe when "
    "parameters are unknown."
)


class CompactMixin:
    catalog: ToolCatalog | None = None
    _compact = False

    async def list_tools(self):
        tools = await super().list_tools()
        if not self._compact or self.catalog is None:
            return tools
        order = {name: index for index, name in enumerate(ENTRY_TOOLS)}
        return sorted(
            (tool for tool in tools if tool.name in order),
            key=lambda tool: order[tool.name],
        )

    async def call_tool(self, name: str, arguments: dict[str, Any]):
        if self._compact and self.catalog is not None and name not in ENTRY_TOOLS:
            raise ToolError(
                f"tool_unavailable: {name} is not exposed in compact mode; use nodepilot_call"
            )
        return await super().call_tool(name, arguments)


def compact_class(base):
    return type(f"Compact{base.__name__}", (CompactMixin, base), {})


def attach_catalog(server, mode: str) -> ToolCatalog:
    catalog = ToolCatalog(mode, server._tool_manager.list_tools())
    server.catalog = catalog
    server._compact = mode == "compact"
    return catalog


def register_entries(server):
    catalog: ToolCatalog = server.catalog

    def nodepilot_search(query: str, limit: int = 5, offset: int = 0) -> dict[str, Any]:
        """搜索已启用工具（名称、别名、参数或用途）。Search enabled NodePilot tools;
        returns names, one-line purposes, operation kinds and next offset."""
        if not isinstance(query, str) or not query.strip():
            return error_payload(
                "invalid_arguments", tool="nodepilot_search", field="query",
                hint="Provide a non-empty search query.",
            )
        if type(limit) is not int or limit < 1:
            return error_payload(
                "invalid_arguments", tool="nodepilot_search", field="limit",
                hint="limit must be a positive integer (maximum 10 per page).",
            )
        if type(offset) is not int or offset < 0:
            return error_payload(
                "invalid_arguments", tool="nodepilot_search", field="offset",
                hint="offset must be a non-negative integer.",
            )
        return catalog.search(query, min(limit, 10), offset)

    def nodepilot_describe(name: str) -> dict[str, Any]:
        """获取单个已启用工具的完整说明和原始参数定义。
        Describe one enabled tool without truncating required fields or defaults."""
        if not isinstance(name, str) or not name.strip():
            return error_payload(
                "invalid_arguments", tool="nodepilot_describe", field="name",
                hint="Provide one exact enabled tool name.",
            )
        result = catalog.describe(name)
        if result is None:
            return error_payload(
                "tool_unavailable", tool=name,
                hint="Tool is not enabled in this catalog; use nodepilot_search to find available names.",
            )
        return result

    async def nodepilot_call(
        ctx: Context,
        name: str,
        arguments: dict[str, Any] | None = None,
        catalog_id: str | None = None,
    ) -> dict[str, Any]:
        """通过精简目录调用一个已启用的业务工具并保留原验证与结果。
        Dispatch once to one enabled NodePilot tool; unknown or hidden names are rejected."""
        if arguments is None:
            arguments = {}
        if not isinstance(name, str) or not name.strip():
            return error_payload(
                "invalid_arguments", tool="nodepilot_call", field="name",
                hint="Provide an exact enabled business tool name.",
            )
        if not isinstance(arguments, dict):
            return error_payload(
                "invalid_arguments", tool=name, field="arguments",
                hint="arguments must be a JSON object.",
            )
        if catalog_id is not None and catalog_id != catalog.version:
            return error_payload(
                "catalog_changed", tool=name,
                hint="Tool catalog changed; refresh the definition with nodepilot_describe.",
                catalog_id=catalog.version,
            )
        if name in ENTRY_TOOLS or name not in catalog.entries:
            return error_payload(
                "tool_unavailable", tool=name,
                hint="Only enabled business tools can be dispatched through nodepilot_call.",
            )
        tool = server._tool_manager.get_tool(name)
        if tool is None:
            return error_payload(
                "tool_unavailable", tool=name,
                hint="Tool is not registered; refresh the tool catalog.",
            )
        model = getattr(getattr(tool, "fn_metadata", None), "arg_model", None)
        if model is not None:
            try:
                model.model_validate(arguments)
            except ValidationError as exc:
                first = exc.errors()[0]
                field = ".".join(str(part) for part in first.get("loc", ())) or "arguments"
                return error_payload(
                    "invalid_arguments", tool=name, field=field,
                    hint=str(first.get("msg", "Invalid argument"))[:200],
                )
        return await server._tool_manager.call_tool(
            name, arguments, context=ctx, convert_result=False
        )

    for fn, name in (
        (nodepilot_search, "nodepilot_search"),
        (nodepilot_describe, "nodepilot_describe"),
        (nodepilot_call, "nodepilot_call"),
    ):
        FastMCP.add_tool(server, fn, name=name)
