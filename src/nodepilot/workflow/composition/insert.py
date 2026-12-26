"""Insert enhancements into an existing UI canvas through the editor patch engine."""

import math
from pathlib import Path
from typing import Any

from ..errors import WorkflowError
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
    workflow_path: str, source_id: str, lora_name: str, strength_model: float = 1.0,
    strength_clip: float = 1.0, apply: bool = False, base_hash: str | None = None,
    object_info_path: str | None = None, out_path: str | None = None,
) -> dict[str, Any]:
    """Insert a LoRA after a checkpoint or LoRA loader. Rewire ALL direct MODEL and
    CLIP consumers. Preview operations first, then pass revision as base_hash to save a copy.
    """
    doc = _load(workflow_path, apply, base_hash)
    source = doc.nodes().get(source_id)
    if (not source or source["type"] not in {"CheckpointLoaderSimple", "LoraLoader"}
            or source.get("mode", 0) != 0
            or [p["type"] for p in source["outputs"][:2]] != ["MODEL", "CLIP"]):
        raise WorkflowError("请选择启用的 CheckpointLoaderSimple 或 LoraLoader")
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
    return _finish(doc, operations, "lora", object_info_path, apply, out_path)
