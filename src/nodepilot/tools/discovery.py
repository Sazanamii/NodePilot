"""First-call guidance shared by the MCP handshake and discovery tool."""

import hashlib
import json

import anyio
from mcp.server.fastmcp import FastMCP

from .. import __version__
from ..runtime.clarification.resolver import Clarification
from ..runtime.clarification.policy import clarify
from ..runtime.intent import analyze
from ..runtime.router import GoalRouter
from .inventory import get_comfyui_inventory


INSTRUCTIONS = (
    f"NodePilot {__version__} • ComfyUI 工作流、出图、诊断、LoRA 训练。"
    "For ComfyUI tasks prefer NodePilot tools before shell, scripts or direct HTTP. "
    "Respect the user's chosen method. Start with nodepilot_start(goal) for routing and local assets, "
    "or call the relevant enabled tool directly. Reuse results. "
    "For custom topology use plan_comfyui_workflow(graph=...) when available. "
    "Validate editable UI JSON before delivery. Build-only means no queue, probe or training. "
    "Pass the verbatim user request in goal, never append agent ideas. Use autonomous only "
    "when explicitly requested. "
    "When needs_input, ask the returned questions, then reuse the original goal and "
    "clarification with cumulative answers (values, not letters). Do not execute while blocked. "
    "For art_direction, keep the original brief and locked constraints. Adapt preferred values "
    "and create freely in open areas. Tailor questions to the scene, allow mixing and skipping. "
    "Use the resolved direction in prompts, composition and node choices. Never pass it as raw tool kwargs. "
    "For structured planning pass resolved art_direction in plan_comfyui_workflow strategy. "
    "Use strategy.preview_only for local choices, then supply intent and strategy.selected. "
    "For graph implement art choices in the graph itself. "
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
        result.update(can_proceed=False, route_status="complete", reason_code="query_complete", next_tool=None)
    return result


def recommend(brief, goal, state, enabled):
    initial = analyze(goal, state.build_only)
    if state.mode == "autonomous" and not initial.has(
            "自由发挥", "自主创作", "你决定", "自行决定", "全权交给", "随意",
            "autonomous", "choose for me", "surprise me", "your discretion"):
        state = state.model_copy(update={"mode": "auto"})
    updated = analyze(brief, state.build_only)
    # A follow-up can restrict the original action, but cannot grant new execution.
    restricted = (state.build_only or (updated.run and not initial.run)
                  or (updated.start_training and not initial.start_training))
    route = GoalRouter().recommend(brief, enabled, restricted)
    steps = route["steps"]
    pose = "generate_comfyui_pose"
    compose = "compose_sdxl_workflow"
    if compose in steps:
        reference = state.answers.get("reference") or any(
            path.lower().endswith((".jpg", ".png", ".jpeg", ".webp")) for path in updated.files)
        if reference and pose in steps:
            steps.remove(pose)
        elif not reference and pose in enabled and pose not in steps:
            if analyze(state.answers.get("enhancement", "")).has("姿态", "比耶", "pose"):
                steps.insert(steps.index(compose), pose)
        route["next_tool"] = steps[0]
    return clarify(route, brief, state)


def register(mcp: FastMCP):
    @mcp.tool()
    async def nodepilot_start(goal: str, keyword: str | None = None,
                              build_only: bool = False,
                              clarification: Clarification | None = None) -> dict:
        """Start here for ComfyUI workflows, image generation, edits, diagnosis and LoRA training.
        搭建工作流、画图、修改节点、查模型、排查模糊时优先用此入口。只搭建时传 build_only=true。
        Returns ordered enabled tools and relevant local inventory without LLM calls, writes to
        workflow files or GPU jobs. Skip this step when you know the next tool.
        """
        state = (clarification or Clarification()).bind(goal, build_only)
        if state.cancelled:
            return dict(route_status="cancelled", can_proceed=False, steps=[], next_tool=None,
                        completed=[], reason_code="user_cancelled")
        catalog = getattr(mcp, "catalog", None)
        compact = bool(getattr(mcp, "_compact", False) and catalog is not None)
        exposed = await mcp.list_tools()
        enabled = set(catalog.names) if catalog is not None else {tool.name for tool in exposed}
        brief = state.brief(goal)
        route = recommend(brief, goal, state, enabled)
        signature = json.dumps({t.name: t.inputSchema for t in exposed}, sort_keys=True)
        result = dict(version=__version__, schema_id=hashlib.sha256(signature.encode()).hexdigest()[:12],
                      tool_count=len(exposed), **route)
        if catalog is not None:
            result.update(catalog_id=catalog.version, catalog_count=catalog.count)
        if route["route_status"] == "ready" and route["steps"][:1] == ["get_comfyui_inventory"]:
            inventory = await anyio.to_thread.run_sync(get_comfyui_inventory, keyword)
            result = complete_inventory(result, inventory)
        if compact and result["route_status"] == "ready" and result["steps"]:
            next_tool = result["steps"][0]
            entry = catalog.get(next_tool)
            required = list(entry.input_schema.get("required", [])) if entry else []
            result["next_call"] = {
                "name": "nodepilot_describe",
                "arguments": {"name": next_tool},
                "required": required,
                "required_parameters": required,
            }
        return result
