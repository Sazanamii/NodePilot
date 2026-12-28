"""Immutable tool catalog derived from actually registered MCP tools."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass

ENTRY_TOOLS = ("nodepilot_start", "nodepilot_search", "nodepilot_describe", "nodepilot_call")
COMPACT_ENTRIES = ("nodepilot_search", "nodepilot_describe", "nodepilot_call")
TRAINING_TOOLS = {
    "list_lora_templates",
    "plan_lora_training",
    "start_lora_training",
    "get_lora_job",
}
EXECUTE_PREFIXES = (
    "submit_", "batch_", "experiment_", "probe_", "retry_", "cancel_", "diagnose_",
    "plan_comfyui_diagnostic_repair", "optimize_", "compare_comfyui_batch",
)
WRITE_PREFIXES = (
    "apply_", "patch_", "insert_", "compose_", "duplicate_", "generate_", "lock_",
    "restore_", "repair_", "remember_", "layout_", "auto_connect_", "select_comfyui_variant",
    "extract_comfyui_subgraph",
)
ALIASES = {
    "插入": "insert add",
    "删除": "delete remove",
    "移除": "remove",
    "修改": "edit update patch modify",
    "编辑": "edit patch",
    "校验": "validate check",
    "验证": "validate verify",
    "诊断": "diagnose debug",
    "排查": "diagnose debug",
    "训练": "train training",
    "实验": "experiment compare",
    "对照": "compare experiment",
    "画布": "canvas",
    "批量": "batch",
    "姿态": "pose",
    "姿势": "pose",
    "图片": "image",
    "图像": "image",
    "修复": "repair",
    "重绘": "region repair",
    "依赖": "dependency lock",
    "锁": "lock",
    "备份": "backup",
    "恢复": "restore",
    "历史": "history",
    "记录": "remember",
    "搜索": "search",
    "查询": "get query inspect",
    "状态": "status job",
    "进度": "progress wait",
    "审核": "review",
    "审查": "review",
    "检查": "inspect check",
    "生成": "generate compose",
    "规划": "plan",
    "组合": "compose insert",
    "子图": "subgraph",
    "布局": "layout",
    "兼容": "compatib",
    "资源": "resource",
    "优化": "optimi",
    "对比": "compare",
    "变体": "variant",
    "模板": "template",
    "提示": "prompt",
    "视角": "region",
    "局部": "region",
    "交接": "handoff replace",
    "替换": "replace",
    "模型": "model inventory",
    "插件": "inventory plugin",
    "节点": "node",
    "工作流": "workflow",
    "工具目录": "catalog search",
}


def parse_tool_mode(value: str | None = None) -> str:
    mode = os.environ.get("NODEPILOT_TOOL_MODE") if value is None else value
    if mode is None:
        return "full"
    if mode not in ("full", "compact"):
        raise ValueError(
            f"Invalid NODEPILOT_TOOL_MODE={mode!r}; expected 'full' or 'compact'"
        )
    return mode


def _one_line(value: str) -> str:
    text = " ".join((value or "").split())
    return text if len(text) <= 140 else text[:137].rstrip() + "..."


def _operation(name: str) -> str:
    if name in TRAINING_TOOLS:
        return "training"
    if name.startswith(EXECUTE_PREFIXES):
        return "execute"
    if name.startswith(WRITE_PREFIXES):
        return "write"
    return "read"


def _previewable(operation: str, schema: dict) -> bool:
    if operation == "read":
        return True
    props = schema.get("properties", {}) if isinstance(schema, dict) else {}
    for flag in ("execute", "apply"):
        spec = props.get(flag)
        if isinstance(spec, dict) and spec.get("type") == "boolean" and spec.get("default") is False:
            return True
    return False


@dataclass(frozen=True)
class CatalogEntry:
    name: str
    description: str
    input_schema: dict
    summary: str
    operation: str
    previewable: bool


class ToolCatalog:
    """One snapshot per process, built from the enabled registered tools."""

    def __init__(self, mode: str, tools):
        entries = []
        for tool in tools:
            name = tool.name
            if name in ENTRY_TOOLS:
                continue
            description = getattr(tool, "description", "") or ""
            schema = (
                getattr(tool, "input_schema", None)
                or getattr(tool, "parameters", None)
                or getattr(tool, "inputSchema", None)
                or {}
            )
            schema = json.loads(json.dumps(schema, ensure_ascii=False))
            operation = _operation(name)
            entries.append(
                CatalogEntry(
                    name=name,
                    description=description,
                    input_schema=schema,
                    summary=_one_line(description) or name,
                    operation=operation,
                    previewable=_previewable(operation, schema),
                )
            )
        entries.sort(key=lambda entry: entry.name)
        self.mode = mode
        self.entries = {entry.name: entry for entry in entries}
        self.names = tuple(entry.name for entry in entries)
        payload = {
            "mode": mode,
            "tools": [
                {
                    "name": entry.name,
                    "description": entry.description,
                    "inputSchema": entry.input_schema,
                }
                for entry in entries
            ],
        }
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        self.version = hashlib.sha256(raw.encode("utf8")).hexdigest()[:12]
        self.count = len(entries)

    def get(self, name: str) -> CatalogEntry | None:
        return self.entries.get(name)

    def _aliases(self, token: str) -> list[str]:
        values = []
        for key, expansion in ALIASES.items():
            if key in token or token in key:
                values.extend(expansion.split())
        return values

    def search(self, query: str, limit: int = 5, offset: int = 0) -> dict:
        needle = " ".join(query.casefold().split())
        tokens = [token for token in needle.split(" ") if token]
        ranked: list[tuple[tuple, CatalogEntry]] = []
        for entry in self.entries.values():
            params = " ".join(entry.input_schema.get("properties", {}).keys()).casefold()
            haystack = " ".join((entry.name, entry.description, params)).casefold()
            matches = True
            score = 3
            for token in tokens:
                expansions = [token, *self._aliases(token)]
                if not any(part in haystack for part in expansions):
                    matches = False
                    break
                if token == entry.name:
                    score = min(score, 0)
                elif token in entry.name:
                    score = min(score, 1)
                elif any(part in entry.name for part in expansions):
                    score = min(score, 1)
                elif token in params or any(part in params for part in expansions):
                    score = min(score, 2)
            if not matches:
                continue
            if entry.name == needle:
                score = 0
            elif entry.name.startswith(needle):
                score = min(score, 1)
            ranked.append(((score, entry.name), entry))
        ranked.sort(key=lambda item: item[0])
        results = [entry for _, entry in ranked]
        total = len(results)
        page = results[offset : offset + limit]
        end = offset + len(page)
        return {
            "query": query,
            "total": total,
            "offset": offset,
            "limit": limit,
            "next_offset": end if end < total else None,
            "catalog_id": self.version,
            "items": [
                {"name": entry.name, "summary": entry.summary, "operation": entry.operation}
                for entry in page
            ],
        }

    def describe(self, name: str) -> dict | None:
        entry = self.entries.get(name)
        if entry is None:
            return None
        return {
            "name": entry.name,
            "description": entry.description,
            "input_schema": entry.input_schema,
            "inputSchema": entry.input_schema,
            "operation": entry.operation,
            "previewable": entry.previewable,
            "catalog_id": self.version,
        }


def schema_id(tools) -> str:
    payload = {}
    for tool in tools:
        name = getattr(tool, "name", None)
        schema = getattr(tool, "inputSchema", None)
        if schema is None:
            schema = getattr(tool, "input_schema", None) or getattr(tool, "parameters", None) or {}
        payload[name] = schema
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf8")).hexdigest()[:12]


def error_payload(code: str, *, tool: str | None = None, field: str | None = None,
                  hint: str = "", **extra) -> dict:
    body = {"code": code}
    if tool is not None:
        body["tool"] = tool
    if field is not None:
        body["field"] = field
    if hint:
        body["hint"] = hint
    body.update(extra)
    return {"status": "error", **body, "error": body}
