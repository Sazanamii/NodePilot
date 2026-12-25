from typing import Any
from uuid import UUID

from ..workflow_editor.validation import validate_document
from ..workflow_editor import WorkflowDocument, NodeRegistry
from ..errors import WorkflowError
from .client import _request


def submit_workflow(workflow_path: str, base_hash: str | None = None,
                    object_info_path: str | None = None) -> dict[str, Any]:
    """Validate and enqueue a trusted UI workflow once. May run GPU computations
    or write outputs. Pass base_hash to submit only the reviewed revision.
    """
    doc = WorkflowDocument.load(workflow_path)
    if base_hash is not None and doc.revision != base_hash:
        raise WorkflowError("工作流版本已变化")
    if any(node["class_type"] == "TrainLoraNode" for node in doc.data.values()):
        raise WorkflowError("LoRA 训练请使用独立的 start_lora_training")
    errors = validate_document(doc, NodeRegistry.load(object_info_path))
    if errors:
        return {"submitted": False, "errors": errors}
    if any(n.get("mode", 0) != 0 for n in doc.canvas["nodes"]):
        raise WorkflowError("含禁用或旁路节点，请在 ComfyUI 画布执行")
    result = _request("/prompt", {"prompt": doc.data, "extra_data": {
        "extra_pnginfo": {"workflow": doc.canvas}
    }})
    return {"submitted": bool(result.get("prompt_id")), "revision": doc.revision, **result}


def get_job(prompt_id: str) -> dict[str, Any]:
    """Read ComfyUI history or queue for one prompt UUID. Never re-submit."""
    try:
        key = str(UUID(prompt_id))
    except ValueError as exc:
        raise WorkflowError("prompt_id 必须是 UUID") from exc
    item = _request("/history/" + key).get(key)
    if item is not None:
        status = item.get("status", {})
        return {"prompt_id": key, "state": status.get("status_str", "unknown"),
                "outputs": item.get("outputs", {}),
                "messages": [] if status.get("completed") else status.get("messages", [])}
    queue = _request("/queue")
    for state in ("running", "pending"):
        if any(row[1] == key for row in queue.get("queue_" + state, [])):
            return {"prompt_id": key, "state": state}
    return {"prompt_id": key, "state": "unknown"}
