from ..batch_generation.tracking import get_comfyui_batch_status
from ..errors import WorkflowError
from ..experiments.service import experiment_comfyui_workflow
from ..workflow_editor import WorkflowDocument
from ..workflow_editor.duplicate import duplicate_workflow
from ..workflow_editor.storage import _read_json
from .service import receipt


def plan_comfyui_diagnostic_repair(diagnostic_id: str, node_id: str | None = None,
                                    field: str | None = None, candidate: str | float | int | None = None,
                                    execute: bool = False, base_hash: str | None = None,
                                    object_info_path: str | None = None) -> dict:
    """Compare original vs one proposed change using the same seed. Preview first.
    For uncertain findings supply a stage, field and replacement after visual review."""
    record = _read_json(receipt(diagnostic_id))
    if "findings" not in record:
        raise WorkflowError("Read the finished diagnosis first")
    doc = WorkflowDocument.load(record["workflow_path"])
    if doc.revision != record["revision"]:
        raise WorkflowError("Source changed since diagnosis")
    if node_id is None and record["findings"]:
        node_id = record["findings"][0]["node_id"]
    if node_id not in record["chain"]:
        return dict(status="needs_review", choices=list(record["chain"]))
    node = doc.data[node_id]
    if not field and candidate is None:
        if node["class_type"] in ("LatentUpscale", "LatentUpscaleBy"):
            field, candidate = "upscale_method", "nearest-exact"
        elif node["class_type"] == "KSampler" and node["inputs"].get("denoise") != 1:
            field, candidate = "denoise", .35
    old = node["inputs"].get(field)
    if not field or old is None or isinstance(old, list) or candidate is None or candidate == old:
        return dict(status="needs_review", node_id=node_id, kind=node["class_type"],
                    fields=[k for k,v in node["inputs"].items() if not isinstance(v,list)])
    if execute and not base_hash:
        raise WorkflowError("Pass base_hash from the experiment preview")
    result = experiment_comfyui_workflow(str(doc.path), {f"{node_id}.{field}":[old,candidate]},
                                         record["seed"], execute, base_hash or doc.revision,
                                         object_info_path)
    return dict(result, baseline=1, proposed=2, diagnostic_id=diagnostic_id)


def select_comfyui_variant(batch_id: str, index: int, out_path: str) -> dict:
    """After comparison, copy a successful experiment variant into a new editable workflow."""
    batch = get_comfyui_batch_status(batch_id)
    job = next((j for j in batch["jobs"] if j.get("index") == index), None)
    if batch["kind"] != "experiment" or not job or job["state"] != "success":
        raise WorkflowError("Select a completed experiment variant")
    return duplicate_workflow(job["workflow_path"], out_path, base_hash=job.get("revision"))
