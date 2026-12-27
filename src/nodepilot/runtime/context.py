"""ContextFormatter interface. See docs/runtime.md for ownership and acceptance criteria."""

import json
import re
import secrets
from pathlib import Path
from typing import Protocol

from .config import ContextSettings
from .contracts import Detail


class ContextFormatter(Protocol):
    def format_result(self, tool: str, result: dict, detail: Detail) -> dict: ...

    def workflow_view(self, graph: dict, level: int, node_id: str | None = None) -> dict: ...


_SECRET = re.compile(
    r"(token|apikey|password|passwd|secret|authorization|cookie|privatekey|base64|imagedata)$"
)
_PRIORITY = (
    "status",
    "state",
    "ok",
    "success",
    "valid",
    "revision",
    "prompt_id",
    "batch_id",
    "diagnostic_id",
    "task_id",
    "action_id",
    "node_id",
    "field",
    "code",
    "resume",
    "resume_params",
    "recovery",
    "retry_params",
    "next_step",
    "next_action",
    "error",
    "errors",
    "node_count",
    "workflow_path",
    "prompt_ids",
    "message",
)


def _clean(value):
    if isinstance(value, dict):
        return {
            str(k): _clean(v)
            for k, v in value.items()
            if not _SECRET.search(re.sub("[^a-z0-9]", "", str(k).lower()))
        }
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, str):
        if value.lower().startswith("data:"):
            return "[redacted]"
        return re.sub(r"(?i)\bBearer\s+[^\s,]+", "Bearer [redacted]", value)
    return value


def _size(value):
    return len(json.dumps(value, ensure_ascii=False, allow_nan=False))


def _ordered(data):
    return dict.fromkeys([k for k in _PRIORITY if k in data] + list(data))


class TaskContextFormatter:
    """Create one instance per authenticated user/task. Discard it at task end.

    References are local opaque keys, never filenames. Only pass public tool
    results here, after inventory projection and canvas authorization.
    """

    def __init__(self, settings: ContextSettings):
        self.settings = settings
        self._details: dict[str, dict] = {}
        if settings.max_return_chars < 160:
            raise ValueError("max_return_chars must be >= 160 for detail pagination")

    def _preview(self, value, limit, width):
        if isinstance(value, dict):
            return {k: self._preview(value[k], limit, width) for k in _ordered(value)}
        if isinstance(value, list):
            items = [self._preview(v, limit, width) for v in value[:limit]]
            if len(value) > limit:
                return dict(total=len(value), items=items, next_offset=limit)
            return items
        if isinstance(value, str) and len(value) > width:
            return dict(length=len(value), preview=value[:width], truncated=True)
        return value

    def format_result(self, tool: str, result: dict, detail: Detail | None = None) -> dict:
        detail = self.settings.default_detail if detail is None else detail
        if detail not in ("summary", "normal", "full"):
            raise ValueError("invalid detail")
        data = _clean(result)
        budget = self.settings.max_return_chars
        limit = self.settings.max_node_candidates
        if detail == "full" and _size(data) <= budget:
            return data
        preview = self._preview(
            {k: v for k, v in data.items() if k != "canvas"},
            limit,
            160 if detail == "summary" else 640,
        )
        if preview == data and _size(data) <= budget:
            return data

        ref = secrets.token_urlsafe(16)
        output = dict(detail_ref=ref, truncated=True)
        for key, value in preview.items():
            if key in output:
                continue
            if _size({**output, key: value}) <= budget:
                output[key] = value
            elif key == "errors" and isinstance(data[key], list):
                locations = [
                    {k: error[k] for k in ("node_id", "field", "code") if k in error}
                    for error in data[key][:limit]
                    if isinstance(error, dict)
                ]
                while locations and _size({**output, key: locations}) > budget:
                    locations.pop()
                if locations:
                    output[key] = locations
            elif isinstance(value, dict):
                # Keep nested error coordinates even when the message is huge.
                subset = {}
                for name, item in value.items():
                    if name == "next_offset" and "items" not in subset:
                        continue
                    if _size({**output, key: {**subset, name: item}}) <= budget:
                        subset[name] = item
                if subset:
                    output[key] = subset
        # Do not spend more context on pagination than the source, except
        # for explicit list caps and UI graphs that must remain whole.
        capped = {"nodes", "candidates", "images", "files", "matches", "canvas"}
        if not capped.intersection(data) and _size(data) <= _size(output):
            return data
        if len(self._details) >= 16:
            self._details.pop(next(iter(self._details)))
        self._details[ref] = data
        return output

    def page(self, ref: str, path: tuple = (), offset: int = 0) -> dict:
        """Navigate sanitized dict keys/list indices. Page strings by character."""
        value = self._details[ref]
        for key in path:
            if isinstance(value, dict) and isinstance(key, str):
                value = value[key]
            elif isinstance(value, list) and type(key) is int and key >= 0:
                value = value[key]
            else:
                raise ValueError("invalid detail path")
        mapping = isinstance(value, dict)
        text = isinstance(value, str)
        values = list(value) if mapping else value if text or isinstance(value, list) else [value]
        total = len(values)
        if type(offset) is not int or not 0 <= offset <= total:
            raise ValueError("invalid offset")
        budget = self.settings.max_return_chars
        end = min(total, offset + (budget if text else self.settings.max_node_candidates))
        while end >= offset:
            items = values[offset:end]
            if mapping:
                items = {k: value[k] for k in items}
            page = dict(total=total, items=items, next_offset=end if end < total else None)
            if _size(page) <= budget and (end > offset or offset == total):
                return json.loads(json.dumps(page, ensure_ascii=False))
            if text:
                end = offset + (end - offset) // 2
                if end == offset:
                    break
            else:
                end -= 1
        # Oversized item: descend into its fields without serializing partial JSON.
        key = values[offset] if mapping else offset
        pointer = dict(
            total=total, expand=key, next_offset=offset + 1 if offset + 1 < total else None
        )
        if _size(pointer) > budget:
            raise ValueError("detail key exceeds budget")
        return pointer

    def workflow_view(self, graph: dict, level: int, node_id: str | None = None) -> dict:
        """Read a UI 0.4 canvas in memory with the editor's revision semantics."""
        from ..workflow.workflow_editor.canvas import read_canvas
        from ..workflow.workflow_editor.document import WorkflowDocument

        if type(level) is not int or level not in range(4) or (level == 2 and node_id is None):
            raise ValueError("expected L0-L3 and node_id for L2")
        doc = WorkflowDocument(Path(), read_canvas(graph), graph)
        view = dict(
            revision=doc.revision,
            node_count=len(doc.data),
            status="pending_seeds" if doc.pending() else "ready",
        )
        if level == 1:
            view.update(
                nodes=doc.summary()["nodes"],
                groups=[g.get("title") for g in graph.get("groups", [])],
            )
        elif level == 2:
            node = doc.summary(str(node_id))["nodes"][0]
            node["downstream"] = [
                dict(node_id=str(link[3]), slot=link[4], output=link[2])
                for link in graph["links"]
                if str(link[1]) == str(node_id)
            ]
            view["node"] = node
        elif level == 3:
            view["canvas"] = graph
        return self.format_result("workflow_view", view, "full")
