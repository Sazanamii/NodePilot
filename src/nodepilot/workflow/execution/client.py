import json
import os
import urllib.error
import urllib.request
from ...runtime.execution.guard import consume_prompt_permit
from ..workflow_editor.registry import DEFAULT_COMFYUI_URL
from ..errors import WorkflowError


def _request(path: str, payload: dict | None = None) -> dict:
    if path == "/prompt" and payload is not None:
        from ..parameters.linework import linework_errors

        errors = linework_errors(payload.get("prompt", {}))
        if errors:
            raise WorkflowError(errors[0]["message"])
        consume_prompt_permit()
    url = os.environ.get("COMFYUI_URL", DEFAULT_COMFYUI_URL).rstrip("/") + path
    data = json.dumps(payload, allow_nan=False).encode() if payload is not None else None
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=30) as response:
            return json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        if path == "/prompt" and exc.code == 400:
            try:
                rejected = json.loads(exc.read(1024 * 1024))
            except ValueError:
                rejected = None
            if isinstance(rejected, dict) and ("error" in rejected or "node_errors" in rejected):
                return dict(error=rejected.get("error"), node_errors=rejected.get("node_errors"))
            raise WorkflowError("ComfyUI HTTP 400: invalid or oversized validation response") from exc
        raise WorkflowError(f"ComfyUI HTTP {exc.code} {exc.read(4096).decode(errors='replace')}") from exc
    except (OSError, ValueError) as exc:
        raise WorkflowError(f"ComfyUI 请求失败 {path} {exc}") from exc
