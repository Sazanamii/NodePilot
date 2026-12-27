import re
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Any

from .health import graph_health
from .registry import NodeRegistry, asset_choices
from .document import _is_link, WorkflowDocument


def _input_specs(schema: dict[str, Any]) -> dict[str, Any]:
    inputs = schema.get("input", {})
    specs = {}
    for group in ("required", "optional"):
        values = inputs.get(group, {})
        if isinstance(values, dict):
            specs.update(values)
    return specs


def _error(
    node_id: str,
    field: str,
    code: str,
    message: str,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "node_id": node_id,
        "field": field,
        "code": code,
        "message": message,
        **extra,
    }


def _validate_value(
    node_id: str, field: str, value: Any, spec: Any
) -> list[dict[str, Any]]:
    if not isinstance(spec, (list, tuple)) or not spec:
        return [
            _error(node_id, field, "invalid_schema", "节点参数定义无效")
        ]
    kind = spec[0]
    if field in ("seed", "noise_seed") and type(value) is int and value >= 2**53:
        return [_error(node_id, field, "unsafe_seed", "种子超出前端安全整数范围")]
    options = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    if kind == "COMBO":
        kind = options.get("options", kind)
    if isinstance(kind, list):
        if any(type(value) is type(choice) and value == choice for choice in kind):
            return []
        return [
            _error(
                node_id,
                field,
                "invalid_choice",
                "参数值不在可选列表中",
                valid_options=kind,
            )
        ]
    valid = True
    if kind == "INT":
        valid = type(value) is int
    elif kind == "FLOAT":
        valid = type(value) in (int, float)
    elif kind == "STRING":
        valid = isinstance(value, str)
    elif kind == "BOOLEAN":
        valid = type(value) is bool
    else:
        return []
    if not valid:
        return [
            _error(
                node_id,
                field,
                "invalid_type",
                f"参数应为 {kind}，实际为 {type(value).__name__}",
            )
        ]
    if kind in {"INT", "FLOAT"}:
        if "min" in options and value < options["min"]:
            return [
                _error(
                    node_id,
                    field,
                    "below_minimum",
                    f"参数不能小于 {options['min']}",
                )
            ]
        if "max" in options and value > options["max"]:
            return [
                _error(
                    node_id,
                    field,
                    "above_maximum",
                    f"参数不能大于 {options['max']}",
                )
            ]
    return []


def port_match(actual: str, expected: str) -> str | None:
    """匹配结果供图校验和连线建议共用。通配符及联合类型需要人工选择。"""
    types = {t.strip() for t in actual.split(",")}
    accepted = {t.strip() for t in expected.split(",")}
    if "*" in types | accepted:
        return "wildcard"
    if types.isdisjoint(accepted):
        return None
    return "exact" if len(types) == len(accepted) == 1 else "union"


def validate_document(
    document: WorkflowDocument, registry: NodeRegistry, draft: bool = False
) -> list[dict[str, Any]]:
    errors = []
    if not draft:
        for key, name in document.pending():
            errors.append(_error(key, name, "pending_seed", "请先使用 set_seeds 写入种子"))
    graph = TopologicalSorter()
    if not document.data:
        errors.append(_error("", "nodes", "empty_graph", "工作流不能为空"))
    for node_id, node in document.data.items():
        if node["class_type"] == "LoadImage":
            from ..pose.maps import generated_map, input_dir
            name = node["inputs"].get("image")
            local = generated_map(name) or (isinstance(name, str) and
                    re.fullmatch(r"nodepilot-repair-[a-f0-9]{24}\.png", name))
            if name not in (asset_choices(registry.nodes.get("LoadImage", {}), "image") or []):
                if local and (input_dir() / name).is_file():
                    registry.include_input_image(name)
                else:
                    registry.check_cached_input(name)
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
        for field in schema.get("input", {}).get("required", {}):
            if not draft and field not in node["inputs"]:
                errors.append(_error(node_id, field, "missing_input", "缺少必填输入"))
        for field, value in node["inputs"].items():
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
            spec = specs[field]
            if _is_link(value):
                source, slot = str(value[0]), value[1]
                if source not in document.data:
                    errors.append(_error(node_id, field, "missing_source", f"找不到来源节点 {source}"))
                    continue
                graph.add(node_id, source)
                upstream = registry.nodes.get(document.data[source]["class_type"], {})
                outputs = upstream.get("output", [])
                if not 0 <= slot < len(outputs):
                    errors.append(_error(node_id, field, "invalid_slot", "输出索引越界"))
                    continue
                expected = "COMBO" if isinstance(spec[0], list) else spec[0]
                actual = outputs[slot]
                if isinstance(actual, str) and isinstance(expected, str):
                    if port_match(actual, expected) is None:
                        errors.append(_error(node_id, field, "link_type", f"{actual} 无法连接到 {expected}"))
                continue
            if not _editable_spec(spec) or (len(spec) > 1 and isinstance(spec[1], dict)
                                            and spec[1].get("forceInput")):
                errors.append(_error(node_id, field, "link_required", "需要节点连接"))
                continue
            errors.extend(_validate_value(node_id, field, value, spec))
    try:
        graph.prepare()
    except CycleError as exc:
        cycle = exc.args[1]
        errors.append(_error(cycle[0], "inputs", "cycle", " -> ".join(cycle)))
    from ..parameters.linework import linework_errors

    if not errors:
        errors.extend(linework_errors(document.data))
    return errors


def validate_workflow(
    workflow_path: str | Path,
    object_info_path: str | Path | None = None,
    refresh_schema: bool = False,
) -> dict[str, Any]:
    document = WorkflowDocument.load(workflow_path)
    registry = NodeRegistry.load(object_info_path, refresh_schema)
    errors = validate_document(document, registry)
    from ..parameters.linework import review_linework

    health = graph_health(document, registry)
    advice = review_linework(document.data) if not errors else []
    return {
        **({"linework_advice": advice} if advice else {}),
        "workflow_path": str(document.path),
        "revision": document.revision,
        "valid": not errors,
        "error_count": len(errors),
        "errors": errors,
        **health,
        "can_submit": not errors and not health["blockers"],
        "checks": ["seed_assignment", "node_types", "input_names", "parameter_values", "required_inputs", "connections", "cycles", "graph_health"],
        "schema_source": registry.source,
    }


def _editable_spec(spec: Any) -> bool:
    return (
        isinstance(spec, (list, tuple))
        and bool(spec)
        and (
            isinstance(spec[0], list)
            or spec[0] in {"INT", "FLOAT", "STRING", "BOOLEAN", "COMBO"}
        )
    )
