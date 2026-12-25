import json
import os
import urllib.error
import urllib.request
from ..workflow_editor.registry import DEFAULT_COMFYUI_URL
from ..errors import WorkflowError


def _request(path: str, payload: dict | None = None) -> dict:
    url = os.environ.get("COMFYUI_URL", DEFAULT_COMFYUI_URL).rstrip("/") + path
    data = json.dumps(payload, allow_nan=False).encode() if payload is not None else None
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise WorkflowError(f"ComfyUI HTTP {exc.code} {exc.read(4096).decode(errors='replace')}") from exc
    except (OSError, ValueError) as exc:
        raise WorkflowError(f"ComfyUI 请求失败 {path} {exc}") from exc
