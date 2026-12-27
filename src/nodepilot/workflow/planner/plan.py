from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..pose.maps import Pose
from ..composition import compose_sdxl_workflow
from ..errors import WorkflowError
from .assets import match_assets


class Intent(BaseModel):
    """Only semantic and sampling decisions, never files or executable operations."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    subject: str = Field(min_length=1)
    negative: str = ""
    scene: str = ""
    action: str = ""
    lighting: str = ""
    background_top: str = ""
    use_lora: bool = False
    use_pose: bool = False
    pose: Pose | None = None
    lora_strength: float | None = None
    lora_clip_strength: float | None = None
    detail: float = Field(default=0, ge=0, le=5)
    brightness: float = Field(default=1, ge=0, le=2)
    two_pass: bool | None = None
    native_refine: bool | None = None
    linework: bool | None = None
    width: int | None = None
    height: int | None = None
    refine_scale: float = Field(default=1, ge=1, le=2)
    agent_params: dict[str, int | float | str] = Field(default_factory=dict)
    asset_hints: dict[Literal["checkpoint", "lora", "pose_model", "pose_image"], str] = Field(default_factory=dict)
    unsupported: list[str] = Field(default_factory=list)


def plan_sdxl_workflow(
    intent: Intent, checkpoint: str | None = None, lora: str | None = None,
    pose_image: str | None = None, pose_model: str | None = None,
    user_params: dict[str, Any] | None = None, object_info_path: str | None = None,
    auto_match: bool = False,
) -> dict[str, Any]:
    """Validate an agent's intent against the same graph used by composition."""
    assets = {"checkpoint": checkpoint}
    if intent.use_lora:
        assets["lora"] = lora
    if intent.pose:
        if pose_image:
            return dict(status="blocked", reason="Choose generated pose or reference image")
        assets["pose_model"] = pose_model
    elif intent.use_pose:
        assets.update(pose_image=pose_image, pose_model=pose_model)
    result = dict(intent=intent.model_dump(), output_path=None)
    if auto_match and not intent.unsupported and not all(assets.values()):
        try:
            report = match_assets(assets, intent.asset_hints, object_info_path)
        except (WorkflowError, OSError) as exc:
            return dict(result, status="blocked", reason=str(exc))
        result["asset_report"] = report
        for role, match in report["matches"].items():
            assets[role] = match["selected"]
    missing = [name for name, value in assets.items() if not value or not value.strip()]
    result["missing_assets"] = missing
    if missing or intent.unsupported:
        return dict(result, status="needs_input", unsupported=intent.unsupported)
    options = intent.model_dump(exclude={"use_lora", "use_pose", "unsupported", "asset_hints"})
    options.update(assets, user_params=user_params, object_info_path=object_info_path)
    try:
        preview = compose_sdxl_workflow(workflow_path="", preview=True, **options)
    except WorkflowError as exc:
        return dict(result, status="blocked", reason=str(exc))
    result.update(preview)
    if preview["success"] and preview.get("lora_guide") and options["lora_strength"] is None:
        card = preview["lora_guide"]
        options["lora_strength"] = card["strength_model"]
        if options["lora_clip_strength"] is None:
            options["lora_clip_strength"] = card["strength_clip"]
    if preview["success"]:
        result.update(status="ready", tool="compose_sdxl_workflow", arguments=options)
    else:
        result.update(status="blocked")
    return result
