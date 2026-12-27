import copy
import json
import os
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from pathlib import Path
from typing import Any

from ..errors import WorkflowError
from .storage import _read_json, _write_json_atomic


SCHEMA_CACHE = Path(".nodepilot/object-info.json")
DEFAULT_COMFYUI_URL = "http://127.0.0.1:8188"


def asset_choices(schema, field):
    """Return None for unknown choices and an empty list for an empty loader."""
    spec = schema.get("input", {}).get("required", {}).get(field)
    if not spec:
        return None
    names = spec[0]
    if names == "COMBO" and len(spec) > 1 and isinstance(spec[1], dict):
        names = spec[1].get("options")
    return [n for n in names if isinstance(n, str)] if isinstance(names, list) else None


class NodeRegistry:
    def __init__(self, nodes: dict[str, Any], source: str):
        self.nodes = nodes
        self.source = source

    def include_input_image(self, name):
        spec = self.nodes.get("LoadImage", {}).get("input", {}).get("required", {}).get("image")
        if not spec:
            return
        choices = spec[0]
        if choices == "COMBO" and len(spec) > 1:
            choices = spec[1].get("options")
        if isinstance(choices, list) and name not in choices:
            choices.append(name)

    def check_cached_input(self, name):
        """Allow a newly added local image while using a stale local loader cache."""
        if (self.source != str(SCHEMA_CACHE.resolve()) or not isinstance(name, str)
                or Path(name).is_absolute() or Path(name).drive
                or Path(name).suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}):
            return
        from ..pose.maps import input_dir
        from ..comfyui_info.snapshot import ComfyUIInfoError
        try:
            if urlsplit(os.environ.get("COMFYUI_URL", DEFAULT_COMFYUI_URL)).hostname not in (
                    "localhost", "127.0.0.1", "::1"):
                return
            base = input_dir().resolve()
            path = (base / name).resolve()
            if path.is_relative_to(base) and path.is_file():
                self.include_input_image(name)
        except (OSError, ValueError, WorkflowError, ComfyUIInfoError):
            return

    @classmethod
    def load(
        cls,
        object_info_path: str | Path | None = None,
        refresh: bool = False,
    ) -> "NodeRegistry":
        if object_info_path is not None:
            path = Path(object_info_path).expanduser().resolve()
            return cls(cls._validate_nodes(_read_json(path), path), str(path))
        if not refresh and SCHEMA_CACHE.is_file():
            try:
                return cls(
                    cls._validate_nodes(_read_json(SCHEMA_CACHE), SCHEMA_CACHE),
                    str(SCHEMA_CACHE.resolve()),
                )
            except WorkflowError:
                pass

        base_url = os.environ.get("COMFYUI_URL", DEFAULT_COMFYUI_URL).rstrip("/")
        url = f"{base_url}/object_info"
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(url, timeout=15) as response:
                nodes = json.load(response)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            raise WorkflowError(
                f"无法获取 ComfyUI 节点定义 {url}: {error}；"
                "请启动 ComfyUI、刷新缓存或提供 object_info_path"
            ) from error
        validated = cls._validate_nodes(nodes, url)
        _write_json_atomic(SCHEMA_CACHE, validated, indent=None)
        return cls(validated, url)

    @staticmethod
    def _validate_nodes(nodes: Any, source: Any) -> dict[str, Any]:
        if not isinstance(nodes, dict) or not nodes:
            raise WorkflowError(f"节点定义不是非空对象: {source}")
        if any(not isinstance(schema, dict) for schema in nodes.values()):
            raise WorkflowError(f"节点定义结构无效: {source}")
        return nodes

    def get(self, class_type: str) -> dict[str, Any]:
        schema = self.nodes.get(class_type)
        if schema is None:
            raise WorkflowError(f"ComfyUI 中不存在节点类型: {class_type}")
        return {"class_type": class_type, **copy.deepcopy(schema)}

    def search(self, query: str, limit: int = 10) -> dict[str, Any]:
        if not 1 <= limit <= 50:
            raise WorkflowError("limit 必须在 1 到 50 之间")
        folded = query.strip().casefold()
        matches = []
        for class_type, schema in self.nodes.items():
            name = str(schema.get("name", class_type))
            category = str(schema.get("category", ""))
            description = str(schema.get("description", ""))
            haystack = f"{class_type}\n{name}\n{category}\n{description}".casefold()
            if folded and folded not in haystack:
                continue
            matches.append(
                {
                    "class_type": class_type,
                    "name": name,
                    "category": category,
                    "description": description[:240],
                    "outputs": schema.get("output", []),
                }
            )
        matches.sort(
            key=lambda item: (
                not item["class_type"].casefold().startswith(folded),
                item["class_type"].casefold(),
            )
        )
        return {
            "query": query,
            "total": len(matches),
            "shown": min(limit, len(matches)),
            "nodes": matches[:limit],
            "schema_source": self.source,
        }
