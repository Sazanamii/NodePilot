from statistics import median

from ..batch_generation.tracking import ROOT
from ..errors import WorkflowError
from ..execution.client import _request
from ..workflow_editor import WorkflowDocument
from ..workflow_editor.storage import _read_json


def plan_comfyui_resources(workflow_path: str, rounds: int = 1,
                           after_oom: bool = False, live: bool = True) -> dict:
    """Estimate wall time from matching tracked runs. Suggest reversible batch reductions
    without submitting. Free VRAM is a snapshot, not a measured peak."""
    if rounds < 1:
        raise WorkflowError("Expected positive rounds")
    doc = WorkflowDocument.load(workflow_path)
    devices, warnings = [], []
    if live:
        try:
            devices = _request("/system_stats").get("devices", [])
        except WorkflowError as exc:
            warnings.append(str(exc))
    gpu = next((d for d in devices if d.get("type") in ("cuda","xpu","mps")), None)
    pressure = bool(gpu and gpu.get("vram_total") and gpu.get("vram_free", 0)/gpu["vram_total"] < .2)
    samples, failures = [], 0
    for path in ROOT.glob("*.json"):
        batch = _read_json(path)
        if batch.get("revision") != doc.revision or batch.get("kind") != "canvas":
            continue
        for j in batch["jobs"]:
            if j["state"] == "success" and j.get("duration_ms") and not set(j.get("cached_nodes", [])) & set(batch.get("sampler_ids", [])):
                samples.append((batch["batch_size"],j["duration_ms"]))
            failures += int(any(e["code"] == "out_of_memory" for e in j.get("errors",[])))
    plans = []
    for k,n in doc.data.items():
        if n["class_type"] not in ("EmptyLatentImage","EmptySD3LatentImage"):
            continue
        size = n["inputs"].get("batch_size")
        if type(size) is not int or size < 1:
            warnings.append(f"Cannot resize linked batch at {k}")
            continue
        proposed = 1 if pressure or after_oom or failures else size
        timing = [ms for b,ms in samples if b == proposed]
        plans.append(dict(node_id=k, original_size=size, batch_size=proposed,
                          batch_count=rounds*size//proposed, timing_samples=len(timing),
                          estimated_seconds=round(median(timing)*rounds*size/proposed/1000,1) if timing else None))
    if len(plans) > 1:
        warnings.append("Multiple latent branches share a queue. Do not multiply rounds independently.")
    if pressure:
        warnings.append("Less than 20% currently free. Loaded weights may be reusable.")
    if after_oom or failures:
        warnings.append("If decoding failed, try VAEDecodeTiled. If sampling failed, lower the upscale factor.")
    result = dict(revision=doc.revision, devices=devices, plans=plans, warnings=warnings,
                  past_oom=failures, controlnet=any(n["class_type"].startswith("ControlNet") for n in doc.data.values()))
    if len(plans) == 1:
        p = plans[0]
        result["batch_arguments"] = dict(batch_size=p["batch_size"], batch_count=p["batch_count"])
        if p["original_size"] != p["batch_size"]:
            result["patch"] = dict(workflow_path=str(doc.path), base_hash=doc.revision, operations=[
                dict(op="set_parameters", node_id=p["node_id"], values={"batch_size":p["batch_size"]})])
    return result
