"""First-call guidance shared by the MCP handshake and discovery tool."""

import hashlib
import json

import anyio
from mcp.server.fastmcp import FastMCP

from .. import __version__
from ..runtime.router import GoalRouter
from .inventory import get_comfyui_inventory


INSTRUCTIONS = (
    f"NodePilot {__version__} • ComfyUI 工作流、出图、诊断、LoRA 训练。"
    "For ComfyUI tasks prefer NodePilot tools before shell, scripts or direct HTTP. "
    "Respect the user's chosen method. Start with nodepilot_start(goal) for routing and local assets, "
    "or call the relevant enabled tool directly. Reuse results. "
    "For custom topology use plan_comfyui_workflow(graph=...) when available. "
    "Validate editable UI JSON before delivery. Build-only means no queue, probe or training. "
    "If tool signatures differ, refresh the MCP connection."
)


def complete_inventory(route: dict, inventory: dict) -> dict:
    """Fold an already-executed inventory step into completed and advance the plan."""
    result = dict(route)
    result["inventory"] = inventory
    if route.get("route_status") != "ready" or route.get("steps", [None])[0] != "get_comfyui_inventory":
        result["completed"] = ["get_comfyui_inventory"]
        return result
    remaining = list(route["steps"])[1:]
    result["completed"] = ["get_comfyui_inventory"]
    result["steps"] = remaining
    if remaining:
        result["next_tool"] = remaining[0]
    else:
        result.update(route_status="complete", reason_code="query_complete", next_tool=None)
    return result


def register(mcp: FastMCP):
    @mcp.tool()
    async def nodepilot_start(goal: str, keyword: str | None = None,
                              build_only: bool = False) -> dict:
        """Start here for ComfyUI workflows, image generation, edits, diagnosis and LoRA training.
        搭建工作流、画图、修改节点、查模型、排查模糊时优先用此入口。只搭建时传 build_only=true。
        Returns ordered enabled tools and relevant local inventory without LLM calls, writes to
        workflow files or GPU jobs. Skip this step when you know the next tool.
        """
        tools = await mcp.list_tools()
        enabled = {tool.name for tool in tools}
        route = GoalRouter().recommend(goal, enabled, build_only)
        signature = json.dumps({t.name: t.inputSchema for t in tools}, sort_keys=True)
        result = dict(version=__version__, schema_id=hashlib.sha256(signature.encode()).hexdigest()[:12],
                      tool_count=len(enabled), **route)
        if route["route_status"] == "ready" and route["steps"][:1] == ["get_comfyui_inventory"]:
            inventory = await anyio.to_thread.run_sync(get_comfyui_inventory, keyword)
            result = complete_inventory(result, inventory)
        return result
