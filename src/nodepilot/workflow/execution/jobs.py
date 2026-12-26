from typing import Any
from uuid import UUID

from ..workflow_editor.health import graph_health
from ..workflow_editor.validation import validate_document
from ..workflow_editor import WorkflowDocument, NodeRegistry
from ..errors import WorkflowError
from .client import _request
from .diagnostics import execution_errors, submission_errors


def submit_workflow(workflow_path: str, base_hash: str | None = None,
                    object_info_path: str | None = None) -> dict[str, Any]:
    """Validate and enqueue a trusted UI workflow once. May run GPU computations
    or write outputs. Pass base_hash to submit only the reviewed revision.
    """
    doc = WorkflowDocument.load(workflow_path)
    if base_hash is not None and doc.revision != base_hash:
        raise WorkflowError("工作流版本已变化")
    registry = NodeRegistry.load(object_info_path)
    health = graph_health(doc, registry)
    errors = validate_document(doc, registry) + health["blockers"]
    if errors:
        return dict(submitted=False, errors=errors, revision=doc.revision, warnings=health["warnings"])
    result = _request("/prompt", {"prompt": doc.data, "extra_data": {
        "extra_pnginfo": {"workflow": doc.canvas}
    }})
    issues = submission_errors(result)
    if not result.get("prompt_id"):
        return dict(submitted=False, revision=doc.revision, errors=issues or [
            dict(code="prompt_rejected", message="ComfyUI did not return a prompt_id")])
    result.pop("node_errors", None)
    return dict(result, submitted=True, revision=doc.revision, warnings=health["warnings"] + issues)


def get_job(prompt_id: str) -> dict[str, Any]:
    """Read ComfyUI history or queue for one prompt UUID. Never re-submit."""
    try:
        key = str(UUID(prompt_id))
    except ValueError as exc:
        raise WorkflowError("prompt_id 必须是 UUID") from exc
    item = _request("/history/" + key).get(key)
    if item is not None:
        status = item.get("status", {})
        errors = execution_errors(status)
        state = status.get("status_str", "unknown")
        if errors:
            state = "interrupted" if errors[-1]["code"] == "interrupted" else "error"
        return dict(prompt_id=key, state=state, outputs=item.get("outputs", {}), errors=errors)
    queue = _request("/queue")
    for state in ("running", "pending"):
        if any(row[1] == key for row in queue.get("queue_" + state, [])):
            return {"prompt_id": key, "state": state}
    return {"prompt_id": key, "state": "unknown"}
