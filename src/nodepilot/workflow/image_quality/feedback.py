"""Translate visual feedback into a bounded, revision-checked editor preview."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..errors import WorkflowError
from ..workflow_editor.document import _is_link
from ..workflow_editor.patch import prepare_patch
from ..workflow_editor.registry import NodeRegistry

FIELDS = {
    "KSampler": {"steps", "cfg", "denoise"},
    "KSamplerAdvanced": {"steps", "cfg"},
    "LoraLoader": {"strength_model", "strength_clip"},
    "ControlNetApplyAdvanced": {"strength"},
    "ImageSharpen": {"alpha"},
    "AdjustBrightness": {"factor"},
}


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    node_id: str
    field: str
    value: int | float | str
    reason: str = Field(min_length=1, max_length=500)


class RepairRegion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    box: list[float] = Field(min_length=4, max_length=4, description="Padded [left,top,right,bottom] in 0..1")
    prompt: str = Field(min_length=1, max_length=1500)


class Feedback(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    preference: Literal["current", "previous", "tie"] | None = None
    verdict: Literal["keep", "adjust", "review", "region"]
    region: RepairRegion | None = None
    findings: list[str] = Field(max_length=12)
    changes: list[Change] = Field(default_factory=list, max_length=8)


def controls(doc, include_prompt):
    result = {}
    nodes = doc.nodes()
    for key, node in doc.data.items():
        if nodes[key].get("mode", 0) != 0:
            continue
        kind = node["class_type"]
        fields = FIELDS.get(kind, set())
        if include_prompt and kind == "CLIPTextEncode":
            fields = {"text"}
        values = {k: v for k, v in node["inputs"].items() if k in fields and not _is_link(v)}
        if values:
            result[key] = dict(kind=kind, values=values)
    return result


def preview_feedback(doc, allowed, feedback, object_info_path):
    if (feedback.verdict == "region") != (feedback.region is not None):
        raise WorkflowError("Only region verdicts require a repair region")
    if feedback.region:
        x, y, r, b = feedback.region.box
        if not (0 <= x < r <= 1 and 0 <= y < b <= 1) or feedback.changes:
            raise WorkflowError("Invalid crop or simultaneous global edits")
    if (feedback.verdict == "adjust") != bool(feedback.changes):
        raise WorkflowError("调整结论必须提供修改项，其他结论不能修改工作流")
    if not feedback.changes:
        return dict(status=feedback.verdict)
    updates = {}
    for change in feedback.changes:
        key, field, value = change.node_id, change.field, change.value
        current = allowed.get(key, {}).get("values", {})
        values = updates.setdefault(key, {})
        if field not in current or field in values or value == current[field]:
            raise WorkflowError("修改项未授权、重复或未产生变化")
        if field == "text":
            if not isinstance(value, str) or not value.strip() or len(value) > 4000:
                raise WorkflowError("提示词无效")
        elif type(value) not in (int, float):
            raise WorkflowError("需要数值参数")
        elif field == "steps" and not 1 <= value <= 100:
            raise WorkflowError("建议步数限于 1 至 100")
        values[field] = value
    ops = [dict(op="set_parameters", node_id=k, values=v) for k, v in updates.items()]
    registry = NodeRegistry.load(object_info_path, False)
    _, changes, errors = prepare_patch(doc, ops, registry)
    if errors:
        return dict(status="blocked", errors=errors)
    return dict(status="preview", changes=changes, tool="apply_comfyui_workflow_patch",
                arguments=dict(workflow_path=str(doc.path), operations=ops,
                               base_hash=doc.revision, object_info_path=object_info_path))
