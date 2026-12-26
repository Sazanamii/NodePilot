"""仅分析未连接的必填输入，不改变图。"""

from collections import defaultdict
from typing import Any

from ..workflow_editor.document import WorkflowDocument
from ..workflow_editor.registry import NodeRegistry
from ..workflow_editor.validation import _editable_spec, _input_specs, port_match


def _reachable(edges, start):
    seen = set()
    pending = [start]
    while pending:
        current = pending.pop()
        if current not in seen:
            seen.add(current)
            pending.extend(edges.get(current, ()))
    return seen


def _outputs(nodes, registry):
    for key, node in nodes.items():
        if node.get("mode", 0) != 0:
            continue
        schema = registry.nodes.get(node["type"], {})
        for slot, (dtype, port) in enumerate(zip(schema.get("output", []), node.get("outputs", []))):
            if isinstance(dtype, str) and dtype and port.get("type") == dtype:
                yield dict(source_id=key, class_type=node["type"], slot=slot,
                           output=port.get("name"), type=dtype)


def _reason(field, expected, specs, candidates):
    if not candidates:
        return "no_candidate"
    if len(candidates) > 1:
        return "multiple_candidates"
    if candidates[0]["match"] != "exact":
        return "non_exact_type"
    if (expected == "CONDITIONING" or field in ("positive", "negative")
            or sum(spec[0] == expected for spec in specs.values()) > 1):
        return "check_role"
    return "unique"


def plan_connections(document: WorkflowDocument, registry: NodeRegistry) -> list[dict[str, Any]]:
    nodes = document.nodes()
    outputs = list(_outputs(nodes, registry))
    edges = defaultdict(set)
    for _, source, _, target, _, _ in document.canvas["links"]:
        edges[str(source)].add(str(target))
    gaps = []
    for key, node in nodes.items():
        if node.get("mode", 0) != 0:
            continue
        schema = registry.nodes.get(node["type"], {})
        ports = {p["name"]: p for p in node.get("inputs", [])}
        downstream = _reachable(edges, key)
        for field, spec in schema.get("input", {}).get("required", {}).items():
            if field in document.data[key]["inputs"]:
                continue
            if _editable_spec(spec) and not (
                len(spec) > 1 and isinstance(spec[1], dict) and spec[1].get("forceInput")
            ):
                continue
            expected = "COMBO" if isinstance(spec[0], list) else spec[0]
            candidates = []
            if isinstance(expected, str) and ports.get(field, {}).get("type") == expected:
                for output in outputs:
                    if output["source_id"] in downstream:
                        continue
                    match = port_match(output["type"], expected)
                    if match:
                        candidates.append(dict(output, match=match))
            reason = _reason(field, expected, _input_specs(schema), candidates)
            gaps.append(dict(node_id=key, class_type=node["type"], field=field,
                             expected=expected, reason=reason, candidates=candidates))

    # 同时补上的多条边也可能共同构成环。整环留给调用方，不按遍历顺序挑选。
    for gap in gaps:
        if gap["reason"] == "unique":
            edges[gap["candidates"][0]["source_id"]].add(gap["node_id"])
    for gap in gaps:
        if gap["reason"] != "unique":
            continue
        source = gap["candidates"][0]
        if source["source_id"] in _reachable(edges, gap["node_id"]):
            gap["reason"] = "cycle_risk"
        else:
            gap["operation"] = dict(op="connect", node_id=gap["node_id"], field=gap["field"],
                                    source_id=source["source_id"], slot=source["slot"])
    return gaps
