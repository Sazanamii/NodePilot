import copy
import secrets
from pathlib import Path
from typing import Any

from ..errors import WorkflowError
from .canvas import SEEDS, make_node, read_canvas, widget_values
from .sync import set_seed, sync_canvas
from .storage import _write_json_atomic
from .registry import NodeRegistry
from .document import _is_link, _compact_value, WorkflowDocument
from .validation import (
    _input_specs,
    _error,
    _validate_value,
    validate_document,
    _editable_spec,
)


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
) -> dict[str, Any]:
    if create:
        path = Path(workflow_path).expanduser().resolve()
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
    candidate = copy.deepcopy(document)
    errors = []
    changes = []
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict) or operation.get("op") not in ("set_seeds", "set_parameters", "connect", "disconnect", "add_node", "remove_node"):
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
        values = operation.get("values")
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
        if op == "add_node":
            kind, inputs = operation.get("class_type"), operation.get("inputs", {})
            if len(node_id) > 15 or not node_id.isascii() or not node_id.isdecimal() or str(int(node_id)) != node_id or node is not None or not isinstance(kind, str) or not isinstance(inputs, dict):
                errors.append(_error(node_id, "node_id", "invalid_node", "节点重复或定义无效"))
                continue
            inputs = copy.deepcopy(inputs)
            if kind not in registry.nodes:
                errors.append(_error(node_id, "class_type", "unknown_node", f"未知节点 {kind}"))
                continue
            make_node(candidate.canvas, node_id, kind, registry.nodes[kind], inputs, operation.get("pos"))
            candidate.data[node_id] = {"class_type": kind, "inputs": inputs}
            changes.append({"op": op, "node_id": node_id})
            continue
        if node is None:
            errors.append(
                _error(node_id, "node_id", "unknown_node", "工作流中不存在该节点")
            )
            continue
        if op == "remove_node":
            candidate.canvas["nodes"].remove(candidate.nodes()[node_id])
            del candidate.data[node_id]
            changes.append({"op": op, "node_id": node_id})
            continue
        if op in ("connect", "disconnect"):
            field = operation.get("field")
            if not isinstance(field, str) or not field:
                errors.append(_error(node_id, "field", "invalid_field", "缺少输入名"))
                continue
            if op == "disconnect":
                if not _is_link(node["inputs"].get(field)):
                    errors.append(_error(node_id, field, "not_connected", "没有连接"))
                    continue
                del node["inputs"][field]
                widgets = widget_values(candidate.nodes()[node_id])
                if field in widgets:
                    node["inputs"][field] = widgets[field]
            else:
                link = [operation.get("source_id"), operation.get("slot")]
                if not _is_link(link) or not isinstance(link[0], str):
                    errors.append(_error(node_id, field, "invalid_link", "连接格式错误"))
                    continue
                node["inputs"][field] = link
            changes.append(dict(operation))
            continue
        if not isinstance(values, dict) or not values:
            errors.append(
                _error(node_id, "values", "invalid_values", "values 必须是非空对象")
            )
            continue
        schema = registry.nodes.get(node["class_type"])
        if schema is None:
            errors.append(
                _error(
                    node_id,
                    "class_type",
                    "unknown_node",
                    f"ComfyUI 中不存在节点类型: {node['class_type']}",
                )
            )
            continue
        specs = _input_specs(schema)
        for field, value in values.items():
            if field not in specs:
                errors.append(
                    _error(
                        node_id,
                        field,
                        "unknown_input",
                        "节点定义中不存在该输入或参数",
                    )
                )
                continue
            if _is_link(node["inputs"].get(field)) or _is_link(value):
                errors.append(
                    _error(
                        node_id,
                        field,
                        "connection_overwrite",
                        "set_parameters 不能覆盖连接",
                    )
                )
                continue
            if not _editable_spec(specs[field]):
                errors.append(
                    _error(
                        node_id,
                        field,
                        "parameter_not_editable",
                        "该输入不是可设置的普通参数",
                    )
                )
                continue
            value_errors = _validate_value(node_id, field, value, specs[field])
            errors.extend(value_errors)
            if not value_errors:
                changes.append(
                    {
                        "node_id": node_id,
                        "field": field,
                        "old_value": _compact_value(node["inputs"].get(field)),
                        "new_value": _compact_value(value),
                    }
                )
                node["inputs"][field] = value
                if field in SEEDS:
                    set_seed(candidate.nodes()[node_id], field, value)

    errors.extend(validate_document(candidate, registry, draft))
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

    sync_canvas(candidate)
    # Reject edits that cannot survive a UI save and reload.
    if read_canvas(candidate.canvas) != candidate.data:
        raise WorkflowError("UI 控件与节点参数不一致，已取消保存")
    _write_json_atomic(output, candidate.canvas)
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
