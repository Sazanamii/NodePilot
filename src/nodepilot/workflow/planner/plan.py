from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..composition import compose_sdxl_workflow
from ..errors import WorkflowError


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
    lora_strength: float = 0.8
    detail: float = Field(default=0, ge=0, le=5)
    brightness: float = Field(default=1, ge=0, le=2)
    refine_scale: float = Field(default=1, ge=1, le=2)
    agent_params: dict[str, int | float | str] = Field(default_factory=dict)
    unsupported: list[str] = Field(default_factory=list)


def plan_sdxl_workflow(
    intent: Intent, checkpoint: str | None = None, lora: str | None = None,
    pose_image: str | None = None, pose_model: str | None = None,
    user_params: dict[str, Any] | None = None, object_info_path: str | None = None,
) -> dict[str, Any]:
    """Validate an agent's intent against the same graph used by composition."""
    assets = {"checkpoint": checkpoint}
    if intent.use_lora:
        assets["lora"] = lora
    if intent.use_pose:
        assets.update(pose_image=pose_image, pose_model=pose_model)
    missing = [name for name, value in assets.items() if not value or not value.strip()]
    result = dict(intent=intent.model_dump(), missing_assets=missing, output_path=None)
    if missing or intent.unsupported:
        return dict(result, status="needs_input", unsupported=intent.unsupported)
    options = intent.model_dump(exclude={"use_lora", "use_pose", "unsupported"})
    options.update(assets, user_params=user_params, object_info_path=object_info_path)
    try:
        preview = compose_sdxl_workflow(workflow_path="", preview=True, **options)
    except WorkflowError as exc:
        return dict(result, status="blocked", reason=str(exc))
    result.update(preview)
    if preview["success"]:
        result.update(status="ready", tool="compose_sdxl_workflow", arguments=options)
    else:
        result.update(status="blocked")
    return result
