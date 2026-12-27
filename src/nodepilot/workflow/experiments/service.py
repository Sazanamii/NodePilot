"""Run reproducible Cartesian parameter experiments on copies of a UI graph."""
from itertools import product
from uuid import uuid4
from math import prod

from ...runtime.execution.guard import before_submit
from ..batch_generation.tracking import ROOT, save, start_batch
from ..errors import WorkflowError
from ..execution.jobs import enqueue_document
from ..workflow_editor import NodeRegistry, WorkflowDocument
from ..workflow_editor.document import _is_link
from ..workflow_editor.health import graph_health
from ..workflow_editor.patch import prepare_patch
from ..workflow_editor.storage import _write_json_atomic


def experiment_comfyui_workflow(workflow_path: str, axes: dict[str, list[str | float | int]],
                                seed: int = 42, execute: bool = False, base_hash: str | None = None,
                                object_info_path: str | None = None) -> dict:
    """Preview up to 32 combinations, e.g. {"9.upscale_method":["nearest-exact","bislerp"],
    "10.denoise":[0.25,0.35]}. Execute with the reviewed base_hash. Each variant
    uses one fixed seed and a new output prefix. Check get_comfyui_batch_status.
    """
    doc = WorkflowDocument.load(workflow_path)
    if (execute or base_hash is not None) and base_hash != doc.revision:
        raise WorkflowError("Preview and pass the current revision as base_hash")
    if not axes or not 1 <= prod(map(len, axes.values())) <= 32 or not 0 <= seed < 2**53:
        raise WorkflowError("Expected 1-32 combinations and a safe seed")
    fixed = {}
    outputs = []
    for k, node in doc.data.items():
        if node["class_type"] == "SaveImage":
            outputs.append(k)
        for field, v in node["inputs"].items():
            if field in ("seed", "noise_seed", "batch_size"):
                if _is_link(v):
                    raise WorkflowError(f"Linked control {k}.{field} cannot be fixed")
                fixed.setdefault(k, {})[field] = 1 if field == "batch_size" else seed
    if not outputs:
        raise WorkflowError("Add a SaveImage output before running experiments")
    registry = NodeRegistry.load(object_info_path, False)
    variants = []
    for values in product(*axes.values()):
        edits = {k: v.copy() for k,v in fixed.items()}
        params = dict(zip(axes, values))
        for key, value in params.items():
            k, _, field = key.partition(".")
            if not field or field in ("seed","noise_seed","batch_size","filename_prefix","control_after_generate"):
                raise WorkflowError(f"Invalid experiment axis {key}")
            edits.setdefault(k, {})[field] = value
        variants.append((params, edits))

    def build(index, edits, run):
        for k in outputs:
            edits.setdefault(k, {})["filename_prefix"] = f"NodePilot/experiments/{run}/{index:02d}_{k}"
        ops = [dict(op="set_parameters", node_id=k, values=v) for k,v in edits.items()]
        candidate, _, errors = prepare_patch(doc, ops, registry)
        health = graph_health(candidate, registry)
        return candidate, errors + health["blockers"], health["warnings"]

    report = dict(status="preview", revision=doc.revision, seed=seed, variants=[])
    for i,(params, edits) in enumerate(variants,1):
        _, errors, warnings = build(i, edits, "preview")
        report["variants"].append(dict(index=i, params=params, errors=errors, warnings=warnings))
        if errors:
            report["status"] = "blocked"
    if not execute or report["status"] == "blocked":
        return report
    batch = start_batch(len(variants), "experiment", revision=doc.revision, seed=seed,
                        source=str(doc.path), axes=axes)
    for i,(params, edits) in enumerate(variants,1):
        graph, errors, warnings = build(i, edits, batch["batch_id"])
        if errors:
            break
        path = (ROOT / batch["batch_id"] / f"{i:02d}.json").resolve()
        graph.canvas.update(id=str(uuid4()), revision=0)
        _write_json_atomic(path, graph.canvas, overwrite=False)
        job = dict(index=i, params=params, workflow_path=str(path), revision=graph.revision, state="unknown")
        batch["jobs"].append(job)
        save(batch)
        try:
            before_submit("experiment", batch_id=batch["batch_id"])
            reply = enqueue_document(graph, warnings)
            job.update(state="pending" if reply["submitted"] else "rejected",
                       prompt_id=reply.get("prompt_id"), errors=reply.get("errors", []))
        except WorkflowError as exc:
            job["reason"] = str(exc)
        save(batch)
        if job["state"] != "pending":
            break
    return dict(batch, status="queued" if len(batch["jobs"]) == len(variants)
                and all(j["state"] == "pending" for j in batch["jobs"]) else "partial")
