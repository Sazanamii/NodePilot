import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..errors import WorkflowError
from ..workflow_editor.canvas import read_canvas
from ..workflow_editor.document import WorkflowDocument
from ..workflow_editor.registry import DEFAULT_COMFYUI_URL
from ..workflow_editor.storage import _write_json_atomic


def _command(**body):
    url = os.environ.get("COMFYUI_URL", DEFAULT_COMFYUI_URL).rstrip("/")
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise WorkflowError("画布桥接仅支持本机 ComfyUI")
    request = urllib.request.Request(url + "/nodepilot/canvas", json.dumps(body, allow_nan=False).encode(),
                                     {"Content-Type": "application/json", "X-NodePilot": "1"})
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=12) as response:
            result = json.load(response)
    except (OSError, ValueError) as exc:
        raise WorkflowError(f"桥接不可用，请检查本机扩展和可见的 ComfyUI 标签页: {exc}") from exc
    if result.get("error"):
        raise WorkflowError(result["error"])
    return result


def _read(tab):
    result = _command(action="read", tab=tab)
    canvas = result["canvas"]
    return result["tab"], WorkflowDocument(Path("live.json"), read_canvas(canvas), canvas)


def get_comfyui_canvas(node_id: str | None = None, tab: str | None = None,
                       out_path: str | None = None) -> dict[str, Any]:
    """Read a visible local ComfyUI tab. Reuse returned tab for all followups.
    Optionally save an editable UI snapshot to a new file. Never queues a job.
    """
    tab, doc = _read(tab)
    view = doc.summary(node_id)
    output = Path(out_path).expanduser().resolve() if out_path else None
    if output:
        _write_json_atomic(output, doc.canvas, overwrite=False)
    return dict(view, workflow_path=str(output) if output else None, tab=tab)
