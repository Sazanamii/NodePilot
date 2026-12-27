"""Wait for one already-submitted prompt. Only history can confirm success."""

import asyncio
import json
import os
from time import monotonic
from urllib.parse import urlsplit

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from ..errors import WorkflowError
from ..workflow_editor.registry import DEFAULT_COMFYUI_URL
from .jobs import get_job


def _ws_url():
    url = urlsplit(os.environ.get("COMFYUI_URL", DEFAULT_COMFYUI_URL))
    if url.scheme not in {"http", "https"}:
        raise WorkflowError("COMFYUI_URL 需要 HTTP 或 HTTPS 地址")
    return url._replace(scheme="wss" if url.scheme == "https" else "ws",
                        path=url.path.rstrip("/") + "/ws", query="", fragment="").geturl()


def _event(raw, key):
    if not isinstance(raw, str):
        return None
    try:
        msg = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    data = msg.get("data") if isinstance(msg, dict) else None
    if not isinstance(data, dict) or data.get("prompt_id") != key:
        return None
    event = msg.get("type")
    if event in ("execution_success", "execution_error", "execution_interrupted"):
        return dict(event="check_history")
    node = data.get("node")
    if event == "executing":
        return dict(event="executing", node_id=str(node)) if node is not None else dict(event="check_history")
    value, total = data.get("value"), data.get("max")
    if (event == "progress" and type(value) is int and type(total) is int and 0 <= value <= total
            and total > 0 and node is not None):
        return dict(event="progress", node_id=str(node), value=value, total=total)
    return None


async def wait_for_job(prompt_id, timeout_seconds=300, notify=None, *, poll=get_job, clock=monotonic):
    if not 1 <= timeout_seconds <= 3600:
        raise WorkflowError("等待时间范围为 1 至 3600 秒")
    deadline = clock() + timeout_seconds
    socket = None
    attempted = False
    last = None
    try:
        while True:
            job = await asyncio.to_thread(poll, prompt_id)
            if job["state"] not in ("running", "pending", "unknown"):
                return dict(job, progress=last)
            key = job.get("prompt_id", prompt_id)
            remaining = deadline - clock()
            if remaining <= 0:
                return dict(job, state="timeout", last_state=job["state"], progress=last,
                            next_tool="get_comfyui_job", arguments={"prompt_id": prompt_id},
                            message="Waiting stopped. ComfyUI may still be running. Check history before retrying.")
            if not attempted:
                attempted = True
                try:
                    socket = await connect(_ws_url(), proxy=None, open_timeout=min(2, remaining),
                                           close_timeout=1, max_size=2**20)
                except (OSError, WebSocketException, TimeoutError):
                    pass
            until = min(deadline, clock() + 2)
            while (delay := until - clock()) > 0:
                if socket is None:
                    await asyncio.sleep(delay)
                    break
                try:
                    raw = await asyncio.wait_for(socket.recv(), delay)
                except TimeoutError:
                    break
                except (OSError, WebSocketException):
                    await socket.close()
                    socket = None
                    continue
                event = _event(raw, key)
                if not event:
                    continue
                if event["event"] == "check_history":
                    break
                if event != last:
                    last = event
                    if notify:
                        await notify(event)
            if clock() >= deadline:
                return dict(job, state="timeout", last_state=job["state"], progress=last,
                            next_tool="get_comfyui_job", arguments={"prompt_id": prompt_id},
                            message="Waiting stopped. ComfyUI may still be running. Check history before retrying.")
    finally:
        if socket is not None:
            await socket.close()
