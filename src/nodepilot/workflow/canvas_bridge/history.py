"""Inspect and restore UI snapshots saved by the local canvas bridge."""

import re
from datetime import datetime, timezone
from typing import Any

from ..errors import WorkflowError
from ..workflow_editor import NodeRegistry, WorkflowDocument
from ..workflow_editor.validation import validate_document
from .client import BACKUPS, _read, _write_canvas


def _backup(backup_id):
    if not re.fullmatch("[0-9a-f]{32}", backup_id):
        raise WorkflowError("备份标识无效")
    path = BACKUPS / (backup_id + ".json")
    if path.is_symlink() or not path.is_file() or path.resolve().parent != BACKUPS.resolve():
        raise WorkflowError("备份文件不可用")
    return WorkflowDocument.load(path)


def list_comfyui_canvas_backups(limit: int = 10, offset: int = 0) -> dict[str, Any]:
    """List recent local canvas snapshots without exposing widget values or prompts."""
    if not 1 <= limit <= 50 or offset < 0:
        raise WorkflowError("limit 应为 1 至 50，offset 不能为负数")
    files = sorted(((p.stat().st_mtime_ns, p.stem) for p in BACKUPS.glob("*.json")
                    if re.fullmatch("[0-9a-f]{32}", p.stem) and not p.is_symlink() and p.is_file()),
                   reverse=True)
    items = []
    for stamp, key in files[offset:offset + limit]:
        entry = dict(backup_id=key, saved_at=datetime.fromtimestamp(stamp / 1e9, timezone.utc).isoformat())
        try:
            doc = _backup(key)
            entry.update(revision=doc.revision, workflow_id=doc.canvas.get("id"),
                         nodes=len(doc.data), links=len(doc.canvas["links"]))
        except WorkflowError:
            entry["unreadable"] = True
        items.append(entry)
    return dict(total=len(files), backups=items)


def _diff(before, after):
    left, right = before.nodes(), after.nodes()
    changed = []
    for key in sorted(left.keys() & right.keys()):
        if left[key] == right[key] and before.data[key] == after.data[key]:
            continue
        old = before.data[key]["inputs"]
        new = after.data[key]["inputs"]
        fields = sorted(k for k in old.keys() | new.keys()
                        if k not in old or k not in new or old[k] != new[k])
        changed.append(dict(node_id=key, fields=fields, moved=left[key].get("pos") != right[key].get("pos")))
    return dict(added=sorted(right.keys() - left.keys()), removed=sorted(left.keys() - right.keys()),
                changed=changed, groups_changed=before.canvas.get("groups") != after.canvas.get("groups"))


def restore_comfyui_canvas(tab: str, base_hash: str, backup_id: str,
                           backup_revision: str | None = None, apply: bool = False,
                           object_info_path: str | None = None) -> dict[str, Any]:
    """Preview restoring a local canvas backup. Apply requires both revisions and backs
    up the current canvas first. No job submission or persistent browser save.
    """
    if not tab:
        raise WorkflowError("请指定目标标签页")
    target = _backup(backup_id)
    if (apply or backup_revision is not None) and target.revision != backup_revision:
        raise WorkflowError("请核对备份版本并传入 backup_revision")
    result, doc = _read(tab)
    if doc.revision != base_hash:
        raise WorkflowError("当前画布已变化，请重新预览")
    view = dict(tab=tab, revision=doc.revision, source_backup_id=backup_id,
                backup_revision=target.revision, diff=_diff(doc, target))
    if doc.revision == target.revision:
        return dict(view, status="unchanged")
    if doc.canvas.get("id") != target.canvas.get("id"):
        return dict(view, status="blocked", reason="备份属于其他工作流，请在画布中手动打开")
    issues = validate_document(target, NodeRegistry.load(object_info_path, False), draft=True) if target.data else []
    if issues:
        return dict(view, status="blocked", errors=issues)
    if not apply:
        return dict(view, status="preview")
    return _write_canvas(result, doc, target, view)
