import copy
from math import isfinite
import secrets
from pathlib import Path
from typing import Any

from ..connections import apply_connection
from ..errors import WorkflowError
from .canvas import CONTROL, update_widgets, SEEDS, make_node, read_canvas, widget_values
from .sync import set_seed, sync_canvas
from .locking import workflow_lock
from .storage import _write_json_atomic, new_workflow_path
from .registry import NodeRegistry
from .document import _is_link, WorkflowDocument
from .validation import _error, validate_document


def apply_workflow_patch(
    workflow_path: str | Path,
    operations: list[dict[str, Any]],
    out_path: str | Path | None = None,
    base_hash: str | None = None,
    overwrite: bool = False,
    object_info_path: str | Path | None = None,
    refresh_schema: bool = False,
    create: bool = False,
    draft: bool = False,
    layout_roles: dict[str, str] | None = None,
) -> dict[str, Any]:
    if create:
        path = new_workflow_path(workflow_path)
        if path.exists() or out_path is not None or base_hash is not None:
            raise WorkflowError("新建时指定不存在的 workflow_path，省略 out_path 和 base_hash")
        document = WorkflowDocument(path, {})
        out_path = path
    else:
        document = WorkflowDocument.load(workflow_path)
    if base_hash is not None and base_hash != document.revision:
        raise WorkflowError(
            f"工作流已变化，base_hash 不匹配: 当前为 {document.revision}"
        )
    if not operations:
        raise WorkflowError("operations 不能为空")
    output = (
        Path(out_path).expanduser().resolve()
        if out_path is not None
        else document.path.with_name(f"{document.path.stem}.edited.json")
    )
    if not overwrite and output.exists():
        raise WorkflowError(f"输出文件已存在，拒绝覆盖: {output}")

    registry = NodeRegistry.load(object_info_path, refresh_schema)
    candidate, changes, errors = prepare_patch(document, operations, registry, draft)
    if errors:
        return {
            "success": False,
            "valid": False,
            "workflow_path": str(document.path),
            "output_path": None,
            "revision": document.revision,
            "changes": [],
            "error_count": len(errors),
            "errors": errors,
            "schema_source": registry.source,
        }

    if create and layout_roles is not None:
        from ..layout.service import arrange
        arrange(candidate, layout_roles)
    with workflow_lock(output):
        # Compare the input again at commit time, including edits without base_hash.
        if not create and WorkflowDocument.load(document.path).revision != document.revision:
            raise WorkflowError("Workflow changed during edit; reload revision and retry")
        _write_json_atomic(output, candidate.canvas, overwrite=overwrite and not create)
    return {
        "success": True,
        "valid": not validate_document(candidate, registry) if draft else True,
        "pending_seeds": candidate.pending(),
        "workflow_path": str(document.path),
        "output_path": str(output),
        "previous_revision": document.revision,
        "revision": candidate.revision,
        "changes": changes,
        "error_count": 0,
        "errors": [],
        "schema_source": registry.source,
    }


def prepare_patch(
    document: WorkflowDocument,
    operations: list[dict[str, Any]],
    registry: NodeRegistry,
    draft: bool = False,
) -> tuple[WorkflowDocument, list[dict[str, Any]], list[dict[str, Any]]]:
    """Apply and round-trip check a candidate in memory without saving it."""
    candidate = copy.deepcopy(document)
    errors = []
    changes = []
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict) or operation.get("op") not in ("set_seeds", "set_parameters", "connect", "disconnect", "add_node", "remove_node", "set_title", "move"):
            errors.append(
                _error(
                    str(index),
                    "op",
                    "unsupported_operation",
                    "未知操作",
                )
            )
            continue
        node_id = str(operation.get("node_id", ""))
        if "values" in operation and "inputs" in operation:
            errors.append(_error(node_id, "values", "ambiguous_values", "Use values or inputs, not both"))
            continue
        values = operation.get("values", operation.get("inputs", {}))
        if not isinstance(values, dict):
            errors.append(_error(node_id, "values", "invalid_values", "Expected an object"))
            continue
        values = copy.deepcopy(values)
        if CONTROL in values and values[CONTROL] not in (
                "fixed", "randomize", "increment", "decrement"):
            errors.append(_error(node_id, CONTROL, "invalid_mode", "Expected fixed, randomize, increment or decrement"))
            continue
        mode = values.pop(CONTROL, None)
        node = candidate.data.get(node_id)
        op = operation["op"]
        if op == "set_seeds":
            seed = operation.get("seed")
            if seed == "random":
                seed = secrets.randbelow(2**50)
            scope = operation.get("scope", "pending")
            if type(seed) is not int or not 0 <= seed < 2**53 or scope not in ("pending", "all"):
                errors.append(_error("", "seed", "invalid_seed", "请指定 random 或 0 到 2^53-1 的整数"))
                continue
            targets = candidate.pending()
            if scope == "all":
                targets = [(key, name) for key, ui in candidate.nodes().items()
                           for name in SEEDS if name in widget_values(ui)
                           and not _is_link(candidate.data[key]["inputs"].get(name))]
            if not targets:
                errors.append(_error("", "seed", "no_seed", "没有符合条件的种子控件"))
            for key, name in targets:
                candidate.data[key]["inputs"][name] = seed
                set_seed(candidate.nodes()[key], name, seed)
                changes.append(dict(op=op, node_id=key, field=name, new_value=seed))
            continue
        if op in ("move", "add_node", "set_title"):
            pos = operation.get("pos")
            if (op == "move" or "pos" in operation) and not (
                isinstance(pos, list) and len(pos) == 2 and
                all(type(x) in (int, float) and isfinite(x) for x in pos)
            ):
                errors.append(_error(node_id, "pos", "invalid_position", "Expected [x, y]"))
                continue
            if (op == "set_title" or "title" in operation) and not isinstance(operation.get("title"), str):
                errors.append(_error(node_id, "title", "invalid_title", "Expected a string"))
                continue
        if op == "add_node":
            kind, inputs = operation.get("class_type"), values
            if len(node_id) > 15 or not node_id.isascii() or not node_id.isdecimal() or str(int(node_id)) != node_id or node is not None or not isinstance(kind, str) or not isinstance(inputs, dict):
                errors.append(_error(node_id, "node_id", "invalid_node", "节点重复或定义无效"))
                continue
            if kind not in registry.nodes:
                errors.append(_error(node_id, "class_type", "unknown_node", f"未知节点 {kind}"))
                continue
            ui = make_node(candidate.canvas, node_id, kind, registry.nodes[kind], inputs, operation.get("pos"))
            candidate.data[node_id] = {"class_type": kind, "inputs": inputs}
            if "title" in operation:
                ui["title"] = operation["title"]
            changes.append({"op": op, "node_id": node_id})
        if op in ("add_node", "set_parameters"):
            if op == "set_parameters" and (values or mode is None):
                from ..parameters import set_node_parameters
                updates, issues = set_node_parameters(candidate, registry, node_id, values)
                changes.extend(updates)
                errors.extend(issues)
            if mode is not None:
                ui = candidate.nodes().get(node_id)
                if not ui or CONTROL not in widget_values(ui):
                    errors.append(_error(node_id, CONTROL, "missing_control", "No seed control on this node"))
                    continue
                old = widget_values(ui)[CONTROL]
                update_widgets(ui, {CONTROL: mode})
                changes.append(dict(node_id=node_id, field=CONTROL, old_value=old, new_value=mode))
            continue
        if op in ("connect", "disconnect"):
            issue = apply_connection(candidate, operation)
            if issue is None:
                changes.append(dict(operation))
            else:
                errors.append(issue)
            continue
        if node is None:
            errors.append(
                _error(node_id, "node_id", "unknown_node", "工作流中不存在该节点")
            )
            continue
        if op in ("set_title", "move"):
            field = "title" if op == "set_title" else "pos"
            ui = candidate.nodes()[node_id]
            changes.append(dict(operation, old_value=ui.get(field)))
            ui[field] = operation[field]
            continue
        if op == "remove_node":
            candidate.canvas["nodes"].remove(candidate.nodes()[node_id])
            del candidate.data[node_id]
            changes.append({"op": op, "node_id": node_id})
            continue
    errors.extend(validate_document(candidate, registry, draft))
    if errors:
        return document, [], errors
    sync_canvas(candidate)
    # Reject edits that cannot survive a UI save and reload.
    if read_canvas(candidate.canvas) != candidate.data:
        raise WorkflowError("UI 控件与节点参数不一致，已取消保存")
    return candidate, changes, []
