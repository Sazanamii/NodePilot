"""ReadCache interface. See docs/runtime.md for ownership and acceptance criteria."""

import hashlib
import json
import re
import time
from collections import OrderedDict
from threading import Lock
from typing import ClassVar, Protocol

from .config import CacheSettings
from .contracts import Task


class ReadCache(Protocol):
    def key(self, task: Task, tool: str, arguments: dict, source_version: str) -> str: ...

    def get(self, key: str) -> dict | None: ...

    def put(self, key: str, result: dict, ttl_seconds: int) -> None: ...

    def invalidate(self, key: str) -> None: ...


class ScopedReadCache:
    SOURCES: ClassVar = {
        "get_comfyui_inventory": "inventory",
        "get_comfyui_node_schema": "node_schema",
        "get_comfyui_workflow": "workflow_summary",
    }

    def __init__(
        self,
        settings: CacheSettings,
        workspace: str,
        server: str,
        capacity: int = 128,
        clock=time.monotonic,
    ):
        if not workspace or not server or capacity < 1:
            raise ValueError("missing scope or invalid capacity")
        self.scope = (workspace, server)
        self.settings = settings
        self.clock = clock
        self.capacity = capacity
        self.entries = OrderedDict()
        self.lock = Lock()

    def key(self, task: Task, tool: str, arguments: dict, source_version: str) -> str:
        source = self.SOURCES.get(tool)
        if not source or not source_version or not getattr(self.settings, source):
            return ""
        args = dict(arguments)
        refresh = args.pop("refresh", False)
        data = (self.scope, tool, args, source_version, task.workflow_revision)
        key = hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()
        if refresh:
            self.invalidate(key)
            return ""
        return key

    def get(self, key: str) -> dict | None:
        with self.lock:
            item = self.entries.get(key)
            if item is None:
                return None
            expires, payload = item
            if self.clock() >= expires:
                del self.entries[key]
                return None
            self.entries.move_to_end(key)
        return json.loads(payload)

    def put(self, key: str, result: dict, ttl_seconds: int) -> None:
        if not key:
            return

        def private(value):
            if isinstance(value, dict):
                return any(
                    re.search(
                        r"token|secret|password|authorization|cookie|api.?key",
                        str(k),
                        re.IGNORECASE,
                    )
                    or private(v)
                    for k, v in value.items()
                )
            return isinstance(value, (tuple, list)) and any(map(private, value))

        if ttl_seconds <= 0 or private(result):
            self.invalidate(key)
            return
        payload = json.dumps(result, ensure_ascii=False, allow_nan=False)
        with self.lock:
            self.entries[key] = (self.clock() + ttl_seconds, payload)
            self.entries.move_to_end(key)
            while len(self.entries) > self.capacity:
                self.entries.popitem(last=False)

    def invalidate(self, key: str) -> None:
        with self.lock:
            self.entries.pop(key, None)
