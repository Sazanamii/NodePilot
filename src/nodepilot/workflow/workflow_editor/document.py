import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import WorkflowError
from .canvas import PENDING, SEEDS, empty_canvas, read_canvas, widget_values
from .storage import _read_json


def _is_link(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) == 2
        and isinstance(value[0], (str, int))
        and not isinstance(value[0], bool)
        and type(value[1]) is int
    )


def _node_sort_key(node_id: str) -> tuple[int, int | str]:
    return (0, int(node_id)) if node_id.isdigit() else (1, node_id)


def _compact_value(value: Any) -> Any:
    if isinstance(value, str) and len(value) > 240:
        return {
            "preview": value[:240],
            "length": len(value),
            "truncated": True,
        }
    return value


@dataclass
class WorkflowDocument:
    path: Path
    data: dict[str, Any]

    canvas: dict[str, Any] = field(default_factory=empty_canvas)

    def nodes(self):
        return {str(n["id"]): n for n in self.canvas["nodes"]}

    def pending(self):
        return [(key, name) for key, node in self.nodes().items()
                for name in node.get("properties", {}).get(PENDING, [])
                if name in SEEDS and self.data[key]["inputs"].get(name) == 0]

    @classmethod
    def load(cls, workflow_path: str | Path) -> "WorkflowDocument":
        path = Path(workflow_path).expanduser().resolve()
        data = _read_json(path)
        try:
            graph = read_canvas(data)
            for node in data["nodes"]:
                pending = node.get("properties", {}).get(PENDING, [])
                if any(field not in SEEDS for field in pending):
                    raise WorkflowError("无效的种子标记")
            return cls(path, graph, data)
        except (KeyError, TypeError, IndexError, AttributeError) as exc:
            raise WorkflowError(f"无效的 UI 画布 {path}: {exc}") from exc

    @property
    def revision(self) -> str:
        serialized = json.dumps(
            self.canvas, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def is_connection(self, value: Any) -> bool:
        return _is_link(value) and str(value[0]) in self.data

    def summary(self, node_id: str | None = None) -> dict[str, Any]:
        selected = [node_id] if node_id is not None else sorted(
            self.data, key=_node_sort_key
        )
        if node_id is not None and node_id not in self.data:
            raise WorkflowError(f"工作流中不存在节点: {node_id}")
        canvas_nodes = self.nodes()
        nodes = []
        for current_id in selected:
            node = self.data[current_id]
            item = {
                "id": current_id,
                "class_type": node["class_type"],
                "pos": canvas_nodes[current_id]["pos"],
                "title": canvas_nodes[current_id].get("title")
                or node["class_type"],
            }
            if node_id is not None:
                parameters = {}
                connections = {}
                for name, value in node["inputs"].items():
                    if self.is_connection(value):
                        connections[name] = value
                    else:
                        parameters[name] = _compact_value(value)
                item["control_after_generate"] = widget_values(canvas_nodes[current_id]).get("control_after_generate")
                item["parameters"] = parameters
                item["connections"] = connections
            nodes.append(item)
        return {
            "workflow_path": str(self.path),
            "revision": self.revision,
            "pending_seeds": self.pending(),
            "node_count": len(self.data),
            "nodes": nodes,
        }


def get_workflow_summary(
    workflow_path: str | Path, node_id: str | None = None
) -> dict[str, Any]:
    return WorkflowDocument.load(workflow_path).summary(node_id)
