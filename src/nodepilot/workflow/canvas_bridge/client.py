import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4


from ...runtime.execution.guard import before_submit
from ..errors import WorkflowError
from ..workflow_editor import NodeRegistry, Operation
from ..workflow_editor.patch import prepare_patch
from ..workflow_editor.validation import validate_document
from ..workflow_editor.canvas import read_canvas
from ..workflow_editor.document import WorkflowDocument
from ..workflow_editor.registry import DEFAULT_COMFYUI_URL
from ..workflow_editor.storage import _write_json_atomic


BACKUPS = Path(".nodepilot", "canvas-backups")


def _command(**body):
    url = os.environ.get("COMFYUI_URL", DEFAULT_COMFYUI_URL).rstrip("/")
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise WorkflowError("画布桥接仅支持本机 ComfyUI")
    request = urllib.request.Request(url + "/nodepilot/canvas", json.dumps(body, allow_nan=False).encode(),
                                     {"Content-Type": "application/json", "X-NodePilot": "1"})
    if body["action"] == "queue":
        before_submit("canvas", batch_id=body.get("batch_id"))
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=125 if body["action"] == "queue" else 12) as response:
            result = json.load(response)
    except (OSError, ValueError) as exc:
        raise WorkflowError(f"桥接不可用，请检查本机扩展和可见的 ComfyUI 标签页: {exc}") from exc
    if result.get("error"):
        raise WorkflowError(result["error"])
    return result


def _read(tab):
    result = _command(action="read", tab=tab)
    canvas = result["canvas"]
    if tab and result["tab"] != tab:
        raise WorkflowError("Unexpected browser tab")
    return result, WorkflowDocument(Path("live.json"), read_canvas(canvas), canvas)


def get_comfyui_canvas(node_id: str | None = None, tab: str | None = None,
                       out_path: str | None = None) -> dict[str, Any]:
    """Read a visible local ComfyUI tab. Reuse returned tab for all followups.
    Optionally save an editable UI snapshot to a new file. Never queues a job.
    """
    result, doc = _read(tab)
    view = doc.summary(node_id)
    view['workflow_id'] = doc.canvas.get('id')
    output = Path(out_path).expanduser().resolve() if out_path else None
    if output:
        _write_json_atomic(output, doc.canvas, overwrite=False)
    return dict(view, workflow_path=str(output) if output else None, tab=result["tab"])


def patch_comfyui_canvas(tab: str, base_hash: str, operations: list[Operation],
                         apply: bool = False, draft: bool = False,
                         object_info_path: str | None = None) -> dict[str, Any]:
    """Preview a patch against a visible tab. With apply, back up the original locally,
    recheck the live graph and update the unsaved canvas. Never queues or saves in the browser.
    """
    if not tab or not operations:
        raise WorkflowError("请选择已读取的标签页并提供操作")
    result, doc = _read(tab)
    if base_hash != doc.revision:
        raise WorkflowError("画布已变化，请重新读取")
    registry = NodeRegistry.load(object_info_path, False)
    candidate, changes, errors = prepare_patch(doc, operations, registry, draft)
    view = dict(tab=tab, revision=doc.revision, changes=changes, errors=errors,
                valid=not errors and not validate_document(candidate, registry),
                status="blocked" if errors else "preview")
    if not apply or errors:
        return view
    return _write_canvas(result, doc, candidate, view)


def backup_canvas(doc):
    backup = (BACKUPS / (uuid4().hex + ".json")).resolve()
    _write_json_atomic(backup, doc.canvas, overwrite=False)
    return dict(backup_path=str(backup), backup_id=backup.stem)


def _write_canvas(result, doc, candidate, view):
    tab = result["tab"]
    view.update(backup_canvas(doc))
    try:
        reply = _command(action="apply", tab=tab, token=result["token"], canvas=candidate.canvas)
        canvas = reply["canvas"]
        actual = WorkflowDocument(doc.path, read_canvas(canvas), canvas)
        if reply["tab"] != tab or actual.data != candidate.data:
            raise WorkflowError("浏览器返回的参数或连线与候选画布不一致")
    except (WorkflowError, KeyError, OSError) as exc:
        return dict(view, status="verify_canvas", reason=str(exc))
    return dict(view, status="applied", output_revision=actual.revision)
