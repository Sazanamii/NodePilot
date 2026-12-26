"""节点接线与 UI 连线同步。整图校验和文件保存由 Patch 统一处理。"""

from typing import Any

from ..errors import WorkflowError
from ..workflow_editor.canvas import widget_values
from ..workflow_editor.document import WorkflowDocument, _is_link
from ..workflow_editor.operations import Connect, Disconnect
from ..workflow_editor.validation import _error


def apply_connection(
    document: WorkflowDocument, operation: Connect | Disconnect
) -> dict[str, Any] | None:
    """修改候选图的单个输入，成功返回 None，失败返回定位到端口的错误。"""
    node_id = str(operation.get("node_id", ""))
    node = document.data.get(node_id)
    if node is None:
        return _error(node_id, "node_id", "unknown_node", "工作流中不存在该节点")
    field = operation.get("field")
    if not isinstance(field, str) or not field:
        return _error(node_id, "field", "invalid_field", "缺少输入名")
    inputs = node["inputs"]
    if operation["op"] == "connect":
        link = [operation.get("source_id"), operation.get("slot")]
        if not _is_link(link) or not isinstance(link[0], str):
            return _error(node_id, field, "invalid_link", "连接格式错误")
        inputs[field] = link
    else:
        if not _is_link(inputs.get(field)):
            return _error(node_id, field, "not_connected", "没有连接")
        widgets = widget_values(document.nodes()[node_id])
        if field in widgets:
            inputs[field] = widgets[field]
        else:
            del inputs[field]
    return None


def sync_connections(document: WorkflowDocument) -> None:
    """将已校验的连线写回画布及两端端口，保留未变更的连线 ID。"""
    canvas, nodes = document.canvas, document.nodes()
    old = {tuple(link[1:5]): link for link in canvas["links"]}
    counter = max([canvas.get("last_link_id", 0)] + [link[0] for link in old.values()])
    links = []
    for node in nodes.values():
        for output in node.get("outputs", []):
            output["links"] = []
    for key, node in nodes.items():
        params = document.data[key]["inputs"]
        ports = {port["name"]: i for i, port in enumerate(node.get("inputs", []))}
        for port in node.get("inputs", []):
            port["link"] = None
        for name, value in params.items():
            if not _is_link(value):
                continue
            source, slot = value
            upstream = nodes[str(source)]
            if name not in ports or slot >= len(upstream.get("outputs", [])):
                raise WorkflowError(f"节点 {key} 的 {name} 缺少对应的画布端口")
            target = ports[name]
            output = upstream["outputs"][slot]
            endpoints = (upstream["id"], slot, node["id"], target)
            link = old.get(endpoints)
            if link is None:
                counter += 1
                link = [counter, *endpoints, output["type"]]
            node["inputs"][target]["link"] = link[0]
            output["links"].append(link[0])
            links.append(link)
    canvas["links"] = sorted(links, key=lambda row: row[0])
    canvas["last_link_id"] = counter
