from pathlib import Path
from typing import Any, Literal

from ..workflow.connections.port_matcher import plan_connections
from ..workflow.parameters.repair import parameter_options, select_parameters
from ..workflow.errors import WorkflowError
from ..workflow.workflow_editor.document import WorkflowDocument
from ..workflow.workflow_editor.patch import prepare_patch
from ..workflow.workflow_editor.registry import NodeRegistry
from ..workflow.workflow_editor.storage import _write_json_atomic
from ..workflow.workflow_editor.validation import validate_document
from .decisions import select_connections
from .recovery import MAX_RETRIES
from .structure import node_operations, node_options, removal_options
from .reviewer import review_workflow_result


def repair_workflow(
    workflow_path: str, apply: bool = False, seed: int | Literal["random"] = "random",
    base_hash: str | None = None, out_path: str | None = None,
    object_info_path: str | None = None, refresh_schema: bool = False,
    retry_count: int = 0, choices: list[dict[str, Any]] | None = None,
    allow_remove: bool = False,
) -> dict[str, Any]:
    """Preview connections, sampler fixes and pending seeds. Apply saves a new UI file only
    after strict validation. Pass the preview revision as base_hash on apply.
    For ambiguous inputs pass choices from plan_comfyui_repair with base_hash.
    Removal choices require explicit allow_remove on both preview and apply.
    Random seeds are sampled again on apply. No generation jobs are submitted.
    """
    if type(retry_count) is not int or retry_count < 0:
        raise WorkflowError("retry_count 必须是非负整数")
    doc = WorkflowDocument.load(workflow_path)
    if base_hash is not None and base_hash != doc.revision:
        raise WorkflowError("工作流已变化，请重新预览")
    registry = NodeRegistry.load(object_info_path, refresh_schema)
    initial = validate_document(doc, registry)
    errors = initial
    gaps = []
    operations = []
    changes = []
    output = None
    candidate = doc
    if choices and not base_hash:
        raise WorkflowError("Repair choices require base_hash")
    parameters = parameter_options(doc, registry, initial)
    targets = {(p["choice"]["node_id"], p["choice"]["field"]) for p in parameters}
    repairable = bool(initial) and all(
        e["code"] in {"missing_input", "pending_seed"} or (e["node_id"], e["field"]) in targets
        for e in initial
    )
    if repairable:
        gaps = plan_connections(doc, registry)
    structural = node_options(doc, registry, gaps) if gaps else []
    if allow_remove and gaps:
        structural += removal_options(doc, gaps)
    if choices:
        if not repairable or not all(isinstance(c, dict) for c in choices):
            raise WorkflowError("Invalid repair choices")
        operations = node_operations(doc, structural, [c for c in choices if "action" in c])
        operations += select_connections(gaps, [c for c in choices if "value" not in c and "action" not in c])
        operations += select_parameters(parameters, [c for c in choices if "value" in c])
    if repairable:
        removed = {op["node_id"] for op in operations if op["op"] == "remove_node"}
        operations += [g["operation"] for g in gaps if "operation" in g
                       and g["node_id"] not in removed and g["operation"]["source_id"] not in removed]
        if doc.pending():
            operations.append(dict(op="set_seeds", scope="pending", seed=seed))
        if operations and retry_count < MAX_RETRIES:
            candidate, changes, errors = prepare_patch(doc, operations, registry, draft=True)
            if not errors:
                errors = validate_document(candidate, registry)
            if apply:
                retry_count += 1
                if not errors:
                    output = (Path(out_path).expanduser().resolve() if out_path else
                              doc.path.with_name(f"{doc.path.stem}.repaired.json"))
                    if WorkflowDocument.load(doc.path).revision != doc.revision:
                        raise WorkflowError("修复期间工作流已变化，请重新预览")
                    _write_json_atomic(output, candidate.canvas, overwrite=False)

    ports = {(gap["node_id"], gap["field"]) for gap in gaps}
    routed = [
        dict(e, code="link_required") if e["code"] == "missing_input"
        and (str(e["node_id"]), e["field"]) in ports else e
        for e in errors
    ]
    result = dict(
        workflow_path=str(doc.path), revision=doc.revision,
        output_path=str(output) if output else None,
        output_revision=candidate.revision if output else None,
        status=("saved" if output else "blocked" if errors else "preview" if initial else "passed"),
        valid=not errors, initial_errors=initial, errors=errors, gaps=gaps,
        node_options=structural, parameter_options=parameters if repairable else [],
        operations=operations, applied_count=len(operations) if output else 0,
        changes=changes if output else [],
    )
    result["review"] = review_workflow_result("workflow_editor", dict(result, errors=routed), retry_count)
    return result
