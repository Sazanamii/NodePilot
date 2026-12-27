"""Insert enhancements into an existing UI canvas through the editor patch engine."""

import math
from pathlib import Path
from typing import Any, Literal

from ..errors import WorkflowError
from ..parameters.lora import local_guide, strengths
from ..workflow_editor.document import WorkflowDocument, _is_link
from ..workflow_editor.patch import prepare_patch
from ..workflow_editor.registry import NodeRegistry
from ..workflow_editor.storage import _write_json_atomic
from ..workflow_editor.validation import validate_document


def _load(path, apply, base_hash):
    doc = WorkflowDocument.load(path)
    if (apply or base_hash is not None) and base_hash != doc.revision:
        raise WorkflowError("请先预览并传入当前版本的 base_hash")
    return doc


def _finish(doc, operations, suffix, object_info_path, apply, out_path):
    registry = NodeRegistry.load(object_info_path, False)
    candidate, _, errors = prepare_patch(doc, operations, registry, draft=True)
    if not errors:
        errors = [e for e in validate_document(candidate, registry) if e["code"] != "pending_seed"]
    output = None
    if apply and not errors:
        output = (Path(out_path).expanduser().resolve() if out_path else
                  doc.path.with_name(f"{doc.path.stem}.{suffix}.json"))
        _load(doc.path, True, doc.revision)
        _write_json_atomic(output, candidate.canvas, overwrite=False)
    return dict(status="blocked" if errors else "saved" if output else "preview",
                success=not errors, valid=not errors and not candidate.pending(),
                errors=errors, pending_seeds=candidate.pending(), operations=operations,
                revision=doc.revision, output_path=str(output) if output else None,
                output_revision=candidate.revision if output else None)


def _next_id(doc):
    return max(doc.canvas.get("last_node_id", 0), max(map(int, doc.data), default=0)) + 1


def insert_comfyui_lora(
    workflow_path: str, source_id: str, lora_name: str, strength_model: float | None = None,
    strength_clip: float | None = None, apply: bool = False, base_hash: str | None = None,
    object_info_path: str | None = None, out_path: str | None = None,
) -> dict[str, Any]:
    """Insert a LoRA after a checkpoint or LoRA loader. Rewire ALL direct MODEL and
    CLIP consumers. Omit strengths for local calibrated defaults. Review lora_guide.
    Preview operations first, then pass revision as base_hash to save a copy.
    """
    doc = _load(workflow_path, apply, base_hash)
    source = doc.nodes().get(source_id)
    if (not source or source["type"] not in {"CheckpointLoaderSimple", "LoraLoader"}
            or source.get("mode", 0) != 0
            or [p["type"] for p in source["outputs"][:2]] != ["MODEL", "CLIP"]):
        raise WorkflowError("请选择启用的 CheckpointLoaderSimple 或 LoraLoader")
    current = source_id
    visited = set()
    checkpoint = None
    while current not in visited:
        visited.add(current)
        fields = doc.data.get(current, {}).get("inputs", {})
        if isinstance(fields.get("ckpt_name"), str):
            checkpoint = fields["ckpt_name"]
            break
        if not _is_link(fields.get("model")):
            break
        current = str(fields["model"][0])
    guide = local_guide(lora_name, checkpoint)
    strength_model, strength_clip = strengths(
        guide, strength_model, strength_clip, default=1.0, coupled=False)
    if not lora_name.strip() or not all(math.isfinite(v) for v in (strength_model, strength_clip)):
        raise WorkflowError("请检查 LoRA 名称和强度")
    key = str(_next_id(doc))
    operations = [dict(op="add_node", node_id=key, class_type="LoraLoader",
                       inputs=dict(model=[source_id, 0], clip=[source_id, 1], lora_name=lora_name,
                                   strength_model=strength_model, strength_clip=strength_clip))]
    for target, node in doc.data.items():
        for field, link in node["inputs"].items():
            if _is_link(link) and link[0] == source_id and link[1] in (0, 1):
                if node["class_type"] == "LoraLoader" and node["inputs"].get("lora_name") == lora_name:
                    raise WorkflowError("该位置已连接相同的 LoRA")
                operations.append(dict(op="connect", node_id=target, field=field,
                                       source_id=key, slot=link[1]))
    if len(operations) == 1:
        raise WorkflowError("该来源没有可改接的 MODEL 或 CLIP 连线")
    result = _finish(doc, operations, "lora", object_info_path, apply, out_path)
    if guide:
        result["lora_guide"] = guide
    return result


def insert_comfyui_controlnet(
    workflow_path: str, sampler_id: str, control_net_name: str, image: str,
    preprocessor: Literal["openpose", "canny", "none"] = "openpose",
    strength: float = 0.8, start_percent: float = 0.0, end_percent: float = 1.0,
    apply: bool = False, base_hash: str | None = None,
    object_info_path: str | None = None, out_path: str | None = None,
) -> dict[str, Any]:
    """Insert ControlNet before one sampler. Use a ComfyUI input filename and a matching
    model. Use none for a prepared control map. Preview, then apply with revision as base_hash.
    """
    doc = _load(workflow_path, apply, base_hash)
    sampler = doc.nodes().get(sampler_id)
    if (not sampler or sampler["type"] not in {"KSampler", "KSamplerAdvanced"}
            or sampler.get("mode", 0) != 0):
        raise WorkflowError("请选择启用的采样器")
    inputs = doc.data[sampler_id]["inputs"]
    fields = ("positive", "negative")
    if not all(_is_link(inputs.get(f)) for f in fields):
        raise WorkflowError("请先补齐采样器正负条件连线")
    if not image.strip() or not control_net_name.strip():
        raise WorkflowError("请选择控制权重和参考图")
    if not 0 <= start_percent < end_percent <= 1 or not math.isfinite(strength) or strength < 0:
        raise WorkflowError("控制强度必须非负，控制区间必须在 0 到 1 内且起点小于终点")
    from ..pose.maps import generated_map
    if generated_map(image) and preprocessor == "openpose":
        preprocessor = "none"
    processors = {"openpose": "OpenposePreprocessor", "canny": "Canny", "none": None}
    if preprocessor not in processors:
        raise WorkflowError("不支持该预处理方式")
    operations = []
    first = _next_id(doc)

    def add(kind, **values):
        key = str(first + len(operations))
        operations.append(dict(op="add_node", node_id=key, class_type=kind, inputs=values))
        return [key, 0]

    guide = add("LoadImage", image=image)
    if processors[preprocessor]:
        guide = add(processors[preprocessor], image=guide)
    control = add("ControlNetLoader", control_net_name=control_net_name)
    applied = add("ControlNetApplyAdvanced", positive=inputs["positive"], negative=inputs["negative"],
                  control_net=control, image=guide, strength=strength,
                  start_percent=start_percent, end_percent=end_percent)
    for slot, field in enumerate(fields):
        operations.append(dict(op="connect", node_id=sampler_id, field=field,
                               source_id=applied[0], slot=slot))
    return _finish(doc, operations, "controlnet", object_info_path, apply, out_path)
