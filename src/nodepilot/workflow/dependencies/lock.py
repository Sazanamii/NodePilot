from pathlib import Path
from typing import Any

from ..errors import WorkflowError
from ..workflow_editor import NodeRegistry, WorkflowDocument
from ..workflow_editor.storage import _read_json, _write_json_atomic
from .inventory import inventory


def _report(current, source, previous=None):
    differences, unknown = [], []
    old = previous or current
    if current["revision"] != old["revision"]:
        differences.append(dict(code="workflow_changed"))
    version = current["comfyui_version"]
    if not version or not old.get("comfyui_version"):
        unknown.append(dict(code="unknown_comfyui_version"))
    elif old["comfyui_version"] != version:
        differences.append(dict(code="comfyui_version", before=old["comfyui_version"], after=version))
    for group in ("nodes", "assets"):
        baseline, live = old[group], current[group]
        for key in sorted(baseline.keys() | live.keys()):
            item = dict(group=group, key=key)
            if key not in live or key not in baseline:
                differences.append(dict(item, code="added" if key in live else "removed"))
                continue
            before, now = baseline[key], live[key]
            if group == "nodes":
                if not now["available"] or now["enabled"] is False:
                    differences.append(dict(item, code="missing_node" if not now["available"] else "disabled_plugin"))
                    continue
                if not now["module"] or (now["plugin"] and not now["version"]):
                    unknown.append(dict(item, code="unknown_provider_version"))
                fields = ("available", "module", "version", "ports")
            else:
                if now["state"] in {"invalid", "unlisted"}:
                    differences.append(dict(item, code=now["state"], name=now.get("name")))
                    continue
                if not now.get("sha256") or not before.get("sha256"):
                    unknown.append(dict(item, code="unverified_asset", state=now["state"]))
                fields = ("name", "category", "size", "sha256", "state")
            for field in fields:
                if before.get(field) != now.get(field):
                    change = dict(item, code=field + "_changed")
                    if field != "ports":
                        change.update(before=before.get(field), after=now.get(field))
                    differences.append(change)
    return dict(status="changed" if differences else "incomplete" if unknown else "match",
                revision=current["revision"], node_types=len(current["nodes"]),
                references=len(current["assets"]), differences=differences, unknown=unknown, **source)


def lock_comfyui_dependencies(workflow_path: str, out_path: str | None = None,
                              root: str | None = None, object_info_path: str | None = None,
                              hash_files: bool = False, refresh: bool = False) -> dict[str, Any]:
    """Create a portable sidecar for a UI graph. Never overwrites. Enable hash_files for
    streaming verification of referenced local weights and inputs, which may be large.
    Supply root explicitly when pairing an external schema with a local installation.
    """
    doc = WorkflowDocument.load(workflow_path)
    output = Path(out_path).expanduser().resolve() if out_path else doc.path.with_suffix(".lock.json")
    registry = NodeRegistry.load(object_info_path, refresh)
    current, source = inventory(doc, registry, root, bool(object_info_path), hash_files, refresh)
    report = _report(current, source)
    if report["differences"]:
        return dict(report, status="blocked", lock_path=None)
    _write_json_atomic(output, current, overwrite=False)
    return dict(report, status="created", lock_path=str(output))


def check_lock(doc, registry, lock_path, root, external, refresh=False):
    old = _read_json(Path(lock_path).expanduser())
    if (not isinstance(old, dict) or old.get("format") != "nodepilot-dependencies-v1"
            or not isinstance(old.get("revision"), str) or type(old.get("hash_files")) is not bool
            or any(not isinstance(old.get(group), dict)
                   or not all(isinstance(v, dict) for v in old[group].values()) for group in ("nodes", "assets"))):
        raise WorkflowError("无效的 NodePilot 依赖清单")
    current, source = inventory(doc, registry, root, external, old["hash_files"], refresh)
    return _report(current, source, old)


def verify_comfyui_dependencies(workflow_path: str, lock_path: str | None = None,
                                root: str | None = None, object_info_path: str | None = None,
                                refresh: bool = False) -> dict[str, Any]:
    """Compare a UI file and local environment to its lock. Unknowns never count as a match."""
    doc = WorkflowDocument.load(workflow_path)
    registry = NodeRegistry.load(object_info_path, refresh)
    return check_lock(doc, registry, lock_path or doc.path.with_suffix(".lock.json"),
                      root, bool(object_info_path), refresh)
