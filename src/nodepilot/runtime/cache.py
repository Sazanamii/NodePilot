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
        self.versions = OrderedDict()
        self.lock = Lock()

    def file_version(self, source, *, refresh=False):
        """Cheap metadata checks are for reads only. Writers still compare full revisions."""

        def identity():
            stat = source.stat()
            return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns

        stamp = identity()
        with self.lock:
            cached = self.versions.get(source)
            if not refresh and cached and cached[0] == stamp and self.clock() < cached[1]:
                self.versions.move_to_end(source)
                return cached[2]
        with source.open("rb") as stream:
            version = hashlib.file_digest(stream, "sha256").hexdigest()
        if stamp != identity():
            return ""
        with self.lock:
            self.versions[source] = (stamp, self.clock() + 60, version)
            self.versions.move_to_end(source)
            while len(self.versions) > self.capacity:
                self.versions.popitem(last=False)
        return version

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
