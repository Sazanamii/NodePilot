"""First-call guidance shared by the MCP handshake and discovery tool."""

import hashlib
from collections import OrderedDict
import json

import anyio
from mcp.server.fastmcp import FastMCP, Context
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import ValidationError

from ..runtime.orchestration.pipeline import Request, Task
from .mcp_adapter import dispatch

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
    "For new UI workflows start with nodepilot_start and follow required_action via flow "
    "{task_id,action}. Use answer with clarification, plan with flow.plan (intent or graph, "
    "checkpoint, selected), then build with flow.workflow_path. Never fabricate user answers. "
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
    tasks = OrderedDict()

    @mcp.tool()
    async def nodepilot_start(ctx: Context, goal: str, keyword: str | None = None,
                              build_only: bool = False,
                              clarification: Clarification | None = None, flow: dict | None = None) -> dict:
        """Start here for ComfyUI workflows, image generation, edits, diagnosis and LoRA training.
        搭建工作流、画图、修改节点、查模型、排查模糊时优先用此入口。只搭建时传 build_only=true。
        Start read-only. Follow required_action using flow={task_id,action}. Pass clarification
        for answer, flow.plan for plan. Only build with flow.workflow_path writes a new file.
        status/cancel available. No GPU jobs.
        """
        try:
            request = Request.model_validate(flow if flow is not None else {})
        except ValidationError:
            return {"error": "Invalid flow arguments", "can_proceed": False}
        task = tasks.get(request.task_id)
        if request.task_id or request.action != "start":
            if not task or task.goal != goal:
                return dict(error="Unknown task or changed original goal", can_proceed=False)
            if task.busy or request.action == "start":
                return task.report(error="Task busy or already started")
            tasks.move_to_end(task.id)
            task.busy = True
        try:
            return await process(ctx, request, task, goal, keyword, build_only, clarification)
        finally:
            if task:
                task.busy = False

    async def process(ctx, request, task, goal, keyword, build_only, clarification):
        catalog = getattr(mcp, "catalog", None)
        compact = bool(getattr(mcp, "_compact", False) and catalog is not None)
        exposed = await mcp.list_tools()
        enabled = set(catalog.names) if catalog is not None else {tool.name for tool in exposed}

        strict = getattr(mcp, "strict_build", False)
        if task and request.action != "answer":
            enabled = getattr(mcp, "flow_tools", enabled)

            async def invoke(name, args):
                if name not in enabled:
                    raise ToolError("Required tool disabled")
                try:
                    value = await dispatch(mcp, ctx, name, args)
                except BaseException:
                    task.record(name, "interrupted")
                    raise
                task.record(name, value.get("status") or (
                    "failed" if value.get("error") or value.get("valid") is False
                    or value.get("success") is False else "returned"))
                return value

            try:
                return await task.advance(request, enabled, invoke)
            except ToolError as exc:
                return task.report(error=str(exc)[:300])
        if task:
            if task.stage != "waiting_user" or not clarification:
                return task.report(error="Expected clarification for a waiting task")
            if not (clarification.answers or clarification.additional_requirements or clarification.cancelled):
                return task.report(error="Provide user answers or explicit skip")
            previous = task.state
            if clarification.goal_id and previous.goal_id != clarification.goal_id:
                return task.report(error="Clarification belongs to another goal")
            if not clarification.cancelled and (
                all(previous.answers.get(k) == v for k, v in clarification.answers.items())
                and clarification.additional_requirements in ("", previous.additional_requirements)
            ):
                return task.report(error="No new user answer")
            clarification = previous.model_copy(update={
                "answers": {**previous.answers, **clarification.answers},
                "additional_requirements": clarification.additional_requirements or previous.additional_requirements,
                "cancelled": clarification.cancelled,
            })
            task.record("answer", "client_supplied")
        elif getattr(mcp, "strict_build", False) and clarification and (
                clarification.round or clarification.answers or clarification.controls
                or clarification.additional_requirements or clarification.creative_freedom == "strict"):
            return dict(error="Start with original goal, answer via flow.task_id", can_proceed=False)
        state = (clarification or Clarification()).bind(goal, build_only)
        if state.cancelled:
            if task:
                task.stage = "cancelled"
                return task.report(route_status="cancelled", can_proceed=False, steps=[], next_tool=None)
            return dict(route_status="cancelled", can_proceed=False, steps=[], next_tool=None,
                        completed=[], reason_code="user_cancelled")
        brief = state.brief(goal)
        route = recommend(brief, goal, state, getattr(mcp, "flow_tools", enabled))
        if strict and route["task"] not in ("compose", "custom_graph"):
            route = recommend(brief, goal, state, enabled)
        signature = json.dumps({t.name: t.inputSchema for t in exposed}, sort_keys=True)
        result = dict(version=__version__, schema_id=hashlib.sha256(signature.encode()).hexdigest()[:12],
                      tool_count=len(exposed), **route)
        if catalog is not None:
            result.update(catalog_id=catalog.version, catalog_count=catalog.count)
        if route["route_status"] == "ready" and route["steps"][:1] == ["get_comfyui_inventory"]:
            inventory = await anyio.to_thread.run_sync(get_comfyui_inventory, keyword)
            result = complete_inventory(result, inventory)
        if task or route["task"] in ("compose", "custom_graph"):
            if not task:
                if len(tasks) >= 64:
                    victim = next((k for k, v in tasks.items() if not v.busy), None)
                    if victim is None:
                        return dict(error="All task slots busy")
                    del tasks[victim]
                task = Task(goal, state)
                tasks[task.id] = task
            task.state = Clarification.model_validate(result.get("clarification", state))
            task.art = result.get("art_direction", {})
            task.preview_only |= "preview_only" in result["constraints"]
            task.record("intent", result["task"])
            if task.art:
                task.record("art_direction")
            task.record("clarification", result["route_status"])
            for name in result["completed"]:
                task.record(name)
            task.stage = {"needs_input": "waiting_user", "ready": "confirmed"}.get(
                result["route_status"], "blocked")
            if result["task"] not in ("compose", "custom_graph"):
                task.stage = "blocked"
            result = task.report(**result)
        if task and task.stage == "confirmed":
            result["flow_hint"] = "Call nodepilot_start with same goal, flow.task_id, action=plan and flow.plan."
        if strict and task:
            result["steps"] = []
            result["next_tool"] = None
            result["can_proceed"] = task.stage == "confirmed"
            if task.stage == "confirmed":
                result["next_call"] = dict(name="nodepilot_start",
                    arguments=dict(goal=goal, flow=dict(task_id=task.id, action="plan")))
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
