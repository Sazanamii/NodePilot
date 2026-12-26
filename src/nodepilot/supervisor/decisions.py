"""Constrain model decisions to unresolved ports on the current canvas."""

import json

from ..workflow.errors import WorkflowError
from ..workflow.workflow_editor.document import WorkflowDocument


def select_connections(gaps, choices):
    allowed = {
        (g["node_id"], g["field"], c["source_id"], c["slot"])
        for g in gaps if g["reason"] in {"multiple_candidates", "check_role"}
        for c in g["candidates"] if c["match"] == "exact"
    }
    selected = {}
    for choice in choices:
        if (not isinstance(choice, dict)
                or set(choice) != {"node_id", "field", "source_id", "slot"}
                or any(type(choice[k]) is not str for k in ("node_id", "field", "source_id"))
                or type(choice["slot"]) is not int):
            raise WorkflowError("Invalid connection choice")
        key = (choice["node_id"], choice["field"])
        source = (choice["source_id"], choice["slot"])
        if (*key, *source) not in allowed or key in selected:
            raise WorkflowError("Duplicate target or unavailable connection")
        selected[key] = source
    return [dict(op="connect", **choice) for choice in choices]


def decision_data(result, include_prompt):
    doc = WorkflowDocument.load(result["workflow_path"])
    if doc.revision != result["revision"]:
        raise WorkflowError("Workflow changed during planning")
    nodes = doc.nodes()
    options = result["parameter_options"] + result["node_options"]
    for gap in result["gaps"]:
        if gap["reason"] not in {"check_role", "multiple_candidates"}:
            continue
        for source in gap["candidates"]:
            if source["match"] != "exact":
                continue
            node = source["source_id"]
            choice = dict(node_id=gap["node_id"], field=gap["field"],
                          source_id=node, slot=source["slot"])
            item = dict(choice=choice, target=gap["class_type"], type=gap["expected"],
                        source=source["class_type"], title=str(nodes[node].get("title", ""))[:100])
            if include_prompt and source["class_type"] == "CLIPTextEncode":
                value = doc.data[node]["inputs"].get("text")
                if isinstance(value, str):
                    item["text"] = value[:300]
            options.append(item)
    return options


def parse_choices(content):
    try:
        choices = json.loads(content)
    except (ValueError, TypeError, RecursionError) as exc:
        raise WorkflowError("Expected a JSON array of repair choices") from exc
    if not isinstance(choices, list):
        raise WorkflowError("Expected a JSON array of repair choices")
    return choices
