"""State is scoped to one local MCP server. No model calls, queue or training."""
from dataclasses import dataclass, field
from secrets import token_hex, randbelow

from pydantic import BaseModel, ConfigDict, Field

from ..clarification.resolver import Clarification


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    task_id: str = ""
    action: str = "start"
    plan: dict = Field(default_factory=dict)
    workflow_path: str = ""
    seed: int | None = Field(default=None, ge=0, lt=2**53)


@dataclass
class Task:
    goal: str
    state: Clarification
    stage: str = "created"
    id: str = field(default_factory=lambda: token_hex(12))
    events: list = field(default_factory=list)
    art: dict = field(default_factory=dict)
    proposal: dict = field(default_factory=dict)
    output: str = ""
    busy: bool = False
    preview_only: bool = False

    def record(self, tool, outcome="ok"):
        self.events.append({"tool": tool, "outcome": outcome})
        del self.events[:-40]

    def report(self, **data):
        next_action = {"waiting_user": "answer", "confirmed": "plan", "planned": "build",
                       "built": "validate", "failed": "inspect_output"}.get(self.stage)
        if self.preview_only and self.stage == "planned":
            next_action = None
        return dict(data, task_id=self.id, stage=self.stage, required_action=next_action,
                    trace=list(self.events), output_path=self.output or None,
                    can_build=self.stage == "planned" and not self.preview_only)

    async def advance(self, request, enabled, invoke):
        action = request.action
        if action == "status":
            return self.report(original_goal=self.goal, user_answers=self.state.answers,
                               art_direction=self.art, proposal=self.proposal)
        if action == "cancel" and self.stage not in ("completed", "cancelled"):
            self.stage = "cancelled"
            return self.report()
        if action == "plan" and self.stage in ("confirmed", "planned"):
            if self.preview_only and request.workflow_path:
                return self.report(error="No output path for preview-only requests")
            self.stage = "confirmed"
            self.proposal = {}
            params = dict(request.plan)
            if set(params) - {"checkpoint", "lora", "pose_model", "pose_image", "intent",
                              "graph", "user_params", "selected", "object_info_path", "auto_match"}:
                return self.report(error="Invalid plan fields")
            selected = params.pop("selected", [])
            strategy = dict(art_direction=self.art, selected=selected)
            if params.get("graph") is not None and isinstance(params["graph"], dict):
                graph = dict(params["graph"])
                if graph.get("seed") is None:
                    graph["seed"] = request.seed if request.seed is not None else randbelow(2**53)
                params["graph"] = graph
            args = dict(params, goal=self.state.brief(self.goal), strategy=strategy)
            planner = "plan_comfyui_workflow"
            if planner not in enabled or "validate_comfyui_workflow" not in enabled:
                return self.report(error="Planner and validator must be enabled")
            # A custom graph owns its loaders and topology.
            preview = {}
            if params.get("graph") is None:
                options = dict(strategy, preview_only=True,
                               include_history="recall_comfyui_experience" in enabled)
                preview = await invoke(planner, dict(args, strategy=options))
                if preview.get("status") != "preview":
                    return self.report(preflight=preview)
                self.record("capabilities", "checked")
                self.record("knowledge", "matched" if preview.get("knowledge") else
                            "no_match" if params.get("checkpoint") else "no_checkpoint")
                if "experience" in preview:
                    self.record("experience", "matched" if preview["experience"] else "no_match")
                else:
                    self.record("experience", "disabled")
                if not params.get("intent") or preview["blocked"]:
                    return self.report(preflight=preview)
            result = await invoke(planner, args)
            if result.get("status") != "ready":
                return self.report(preflight=preview, planning=result)
            if result["tool"] not in enabled:
                return self.report(error="Builder disabled")
            self.proposal = {"tool": result["tool"], "arguments": result["arguments"]}
            if result["tool"] == "compose_sdxl_workflow" and request.seed is not None:
                self.proposal["arguments"]["seed"] = request.seed
            self.stage = "planned"
            return self.report(preflight=preview, roles=result.get("roles"),
                               sampling=result.get("sampling"), proposal=self.proposal)
        if action == "build" and self.stage == "planned":
            if self.preview_only or not request.workflow_path.strip():
                return self.report(error="Preview only or missing new workflow path")
            tool = self.proposal["tool"]
            args = dict(self.proposal["arguments"], workflow_path=request.workflow_path)
            if tool == "compose_sdxl_workflow":
                args["seed"] = request.seed if request.seed is not None else args.get("seed", randbelow(2**53))
            elif tool != "apply_comfyui_workflow_patch" or not args.get("create"):
                return self.report(error="Only new workflows are allowed")
            elif request.seed is not None:
                return self.report(error="Set graph.seed during planning")
            # An interrupted write must never be automatically repeated.
            self.stage = "failed"
            result = await invoke(tool, args)
            if not result.get("success") or not result.get("output_path"):
                return self.report(build=result)
            self.output = result["output_path"]
            self.stage = "built"
        if self.stage == "built" and action in ("build", "validate"):
            check = await invoke("validate_comfyui_workflow", dict(
                workflow_path=self.output, object_info_path=self.proposal["arguments"].get("object_info_path")))
            if check.get("valid") and not check.get("blockers"):
                self.stage = "completed"
            return self.report(validation=check)
        return self.report(error="Invalid transition")
