"""设置单个 ComfyUI 节点的字面参数，保留连线和未指定的控件。"""

from typing import Any

from ..workflow_editor.canvas import SEEDS
from ..workflow_editor.document import WorkflowDocument, _compact_value, _is_link
from ..workflow_editor.registry import NodeRegistry
from ..workflow_editor.sync import set_seed
from ..workflow_editor.validation import (
    _editable_spec,
    _error,
    _input_specs,
    _validate_value,
)


def set_node_parameters(
    document: WorkflowDocument,
    registry: NodeRegistry,
    node_id: str,
    values: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """先校验全部字段，再更新内存中的节点。返回变更列表和错误列表。

    例如 values={"steps": 30, "cfg": 6.5}。省略 seed 时保留待填状态。
    整张画布的同步、校验和文件保存由 Patch 统一处理。
    """
    node = document.data.get(node_id)
    if node is None:
        return [], [_error(node_id, "node_id", "unknown_node", "工作流中不存在该节点")]
    if not isinstance(values, dict) or not values:
        return [], [_error(node_id, "values", "invalid_values", "values 必须是非空对象")]
    schema = registry.nodes.get(node["class_type"])
    if schema is None:
        return [], [_error(node_id, "class_type", "unknown_node",
                           f"ComfyUI 中不存在节点类型: {node['class_type']}")]

    inputs = node["inputs"]
    specs = _input_specs(schema)
    errors = []
    for field, value in values.items():
        if field not in specs:
            errors.append(_error(node_id, field, "unknown_input", "节点定义中不存在该输入或参数"))
        elif _is_link(inputs.get(field)) or _is_link(value):
            errors.append(_error(node_id, field, "connection_overwrite", "set_parameters 不能覆盖连接"))
        elif not _editable_spec(specs[field]):
            errors.append(_error(node_id, field, "parameter_not_editable", "该输入不是可设置的普通参数"))
        else:
            errors.extend(_validate_value(node_id, field, value, specs[field]))
    if errors:
        return [], errors

    changes = []
    for field, value in values.items():
        changes.append({
            "node_id": node_id,
            "field": field,
            "old_value": _compact_value(inputs.get(field)),
            "new_value": _compact_value(value),
        })
        inputs[field] = value
        if field in SEEDS:
            set_seed(document.nodes()[node_id], field, value)
    return changes, []
