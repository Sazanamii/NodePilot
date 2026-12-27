from ..errors import WorkflowError
from ..execution.probe import probe_comfyui_workflow
from ..execution.jobs import get_job
from ..experiments.report import output_path
from ..graph import ordered
from ..image_quality.analysis import inspect_image, load_image
from ..workflow_editor import WorkflowDocument
from ..workflow_editor.document import _is_link

# Trace the image chain only, excluding conditioning, model and mask branches.
STAGES = {
    "KSampler": ("latent_image",), "KSamplerAdvanced": ("latent_image",),
    "LatentUpscale": ("samples",), "LatentUpscaleBy": ("samples",),
    "VAEDecode": ("samples",), "VAEDecodeTiled": ("samples",),
    "VAEEncode": ("pixels",), "VAEEncodeTiled": ("pixels",),
    "ImageScale": ("image",), "ImageScaleBy": ("image",),
    "ImageUpscaleWithModel": ("image",), "ImageSharpen": ("image",),
    "ImageCompositeMasked": ("destination","source"), "LatentComposite": ("samples_to","samples_from"),
    "LatentCrop": ("samples",), "ImageCrop": ("image",), "AdjustBrightness": ("images",),
}


def diagnose_comfyui_stages(workflow_path: str, output_id: str | None = None,
                            seed: int = 42, execute: bool = False, save_latent: bool = False,
                            base_hash: str | None = None, object_info_path: str | None = None,
                            vae_id: str | None = None) -> dict:
    """Trace a SaveImage/PreviewImage branch automatically. Preview, then execute with revision.
    Pass returned diagnostic_id to read_comfyui_diagnosis. Unknown transforms are reported."""
    from uuid import uuid4
    from ..workflow_editor.storage import _write_json_atomic
    doc = WorkflowDocument.load(workflow_path)
    if (execute or base_hash is not None) and base_hash != doc.revision:
        raise WorkflowError("Preview first and supply base_hash")
    outputs = [k for k,n in doc.data.items() if n["class_type"] in ("SaveImage","PreviewImage")]
    if output_id is None and len(outputs) == 1:
        output_id = outputs[0]
    if output_id not in outputs:
        return dict(status="needs_output", choices=outputs)
    chain, unknown = {}, []
    for k in ordered(doc, [output_id]):
        n = doc.data[k]
        kind = n["class_type"]
        fields = STAGES.get(kind, ("image","images","samples","pixels","latent_image"))
        inputs = [str(n["inputs"][f][0]) for f in fields if _is_link(n["inputs"].get(f))]
        chain[k] = dict(kind=kind, parents=inputs)
    stack = [output_id]
    keep = set()
    while stack:
        key = stack.pop()
        if key in keep:
            continue
        keep.add(key)
        stack.extend(chain[key]["parents"])
    selected = {}
    for k,stage in chain.items():
        if k in keep and k != output_id:
            if stage["kind"] in STAGES:
                selected[k] = stage
            elif stage["kind"] not in ("LoadImage","EmptyLatentImage","EmptySD3LatentImage"):
                unknown.append(k)
    if not selected:
        return dict(status="needs_manual_probe", unknown=unknown)
    result = probe_comfyui_workflow(workflow_path, list(selected), seed, save_latent, execute,
                                    vae_id, base_hash=doc.revision, object_info_path=object_info_path)
    result.update(chain=selected, unknown=unknown, workflow_path=str(doc.path))
    if result["submitted"]:
        result["diagnostic_id"] = uuid4().hex
        _write_json_atomic(receipt(result["diagnostic_id"]), result, overwrite=False)
    return result


def receipt(key):
    from pathlib import Path
    from uuid import UUID
    return Path(".nodepilot/diagnostics") / (UUID(key).hex + ".json")


def read_comfyui_diagnosis(diagnostic_id: str, output_dir: str) -> dict:
    """Compare each stage only to its own upstream branch. Flags are review candidates."""
    from ..workflow_editor.storage import _read_json, _write_json_atomic
    record = _read_json(receipt(diagnostic_id))
    job = get_job(record["prompt_id"])
    if job["state"] != "success":
        return job
    measurements, findings = {}, []
    for k, stage in record["chain"].items():
        node_id = record["stages"][k]["image_id"]
        images = job["outputs"].get(node_id, {}).get("images", [])
        if not images:
            raise WorkflowError(f"Missing probe output for node {k}")
        path = output_path(output_dir, images[0])
        stats = inspect_image(load_image(str(path)))
        metrics = stats["metrics"]
        measurements[k] = dict(path=str(path), **stats)
        for parent in stage["parents"][:1]:
            if parent not in measurements or "Crop" in stage["kind"]:
                continue
            prev = measurements[parent]["metrics"]
            flags = []
            a,b = prev.get("gradient_ratio_xy"), metrics.get("gradient_ratio_xy")
            if a and b and max(a/b,b/a) > 1.6:
                flags.append("direction_change")
            if metrics.get("row_shift",{}).get("shifted_fraction",0) > prev.get("row_shift",{}).get("shifted_fraction",0)+.12:
                flags.append("row_shift")
            if metrics.get("high_pass_energy",0) < .5 * prev.get("high_pass_energy",0):
                flags.append("detail_loss")
            if flags:
                findings.append(dict(node_id=k, upstream=parent, kind=stage["kind"], flags=flags))
    record.update(measurements=measurements, findings=findings)
    _write_json_atomic(receipt(diagnostic_id), record)
    return dict(status="review" if findings else "no_threshold_crossing", diagnostic_id=diagnostic_id,
                findings=findings, first_candidate=findings[0] if findings else None,
                measurements=measurements, unknown=record["unknown"])
