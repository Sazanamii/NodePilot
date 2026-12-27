from typing import Any
from uuid import uuid4

from ..errors import WorkflowError
from .document import WorkflowDocument
from .storage import new_workflow_path, _write_json_atomic


def duplicate_workflow(workflow_path: str, out_path: str, base_hash: str | None = None) -> dict[str, Any]:
    """Copy an editable UI graph under a fresh workflow ID. Never overwrite.
    A bare output filename goes to the ComfyUI workflow folder.
    """
    doc = WorkflowDocument.load(workflow_path)
    if base_hash is not None and doc.revision != base_hash:
        raise WorkflowError("Workflow changed")
    path = new_workflow_path(out_path)
    if path.suffix.lower() != ".json":
        raise WorkflowError("Expected a .json destination")
    doc.canvas.update(id=str(uuid4()), revision=0)
    _write_json_atomic(path, doc.canvas, overwrite=False)
    return dict(output_path=str(path), workflow_id=doc.canvas["id"], revision=doc.revision)
