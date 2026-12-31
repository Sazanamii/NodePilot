"""Local, evidence-linked decisions. Never rewrite global sampling defaults."""
from collections import Counter
from heapq import nlargest
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from ..batch_generation.tracking import get_comfyui_batch_status
from ..errors import WorkflowError
from ..workflow_editor import WorkflowDocument
from ..workflow_editor.storage import _read_json, _write_json_atomic

ROOT = Path(".nodepilot/experience")


def context(doc):
    return dict(models=sorted(str(n["inputs"][field]) for n in doc.data.values()
                              for field in ("ckpt_name","lora_name","control_net_name","unet_name")
                              if field in n["inputs"]),
                nodes=dict(Counter(n["class_type"] for n in doc.data.values())))


def sampling_context(doc):
    fields = ("steps", "cfg", "denoise", "sampler_name", "scheduler", "width", "height",
              "strength_model", "strength_clip", "scale_by", "upscale_method")
    return {key: {k: v for k, v in node["inputs"].items()
                  if k in fields and type(v) in (str, int, float)}
            for key, node in doc.data.items()
            if node["class_type"] in ("EmptyLatentImage", "KSampler", "KSamplerAdvanced",
                                      "LoraLoader", "LatentUpscaleBy")}


def strategy_history(assets):
    """Small advisory view only. Never promote filename matches to verified defaults."""
    if not assets.get("checkpoint"):
        return []
    models = sorted(assets[k] for k in ("checkpoint", "lora", "pose_model") if assets.get(k))
    paths = nlargest(100, ROOT.glob("*.json"), key=lambda p: p.stat().st_mtime_ns)
    results = []
    for path in paths:
        try:
            item = _read_json(path)
            if item["context"]["models"] != models or item["verdict"] not in ("preferred", "rejected"):
                continue
            parameters = {k: v for k, v in item["parameters"].items()
                          if k.rsplit(".", 1)[-1] in ("steps", "cfg", "scheduler", "sampler_name",
                                                       "denoise", "strength_model", "strength_clip")
                          and len(k) <= 64 and type(v) in (str, int, float) and len(str(v)) <= 64}
            if parameters:
                results.append(dict(id=path.stem, verdict=item["verdict"], seed=item["seed"],
                                    parameters=dict(list(parameters.items())[:6]), match="filename_only"))
        except (WorkflowError, OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
        if len(results) == 3:
            break
    return results


def remember_comfyui_experiment(batch_id: str, index: int, note: str,
                                verdict: Literal["preferred","rejected","inconclusive"]) -> dict:
    """Remember an explicit assessment of an experiment with output and parameter references."""
    batch = get_comfyui_batch_status(batch_id, update=False)
    job = next((j for j in batch["jobs"] if j.get("index") == index), None)
    if not note.strip() or batch["kind"] != "experiment" or not job:
        raise WorkflowError("Provide a recorded experiment index and a nonempty review")
    if job["state"] not in ("success","error","rejected") or (
            verdict == "preferred" and job["state"] != "success"):
        raise WorkflowError("Refresh batch status first. Only successful variants can be preferred")
    doc = WorkflowDocument.load(job["workflow_path"])
    if job.get("revision") and doc.revision != job["revision"]:
        raise WorkflowError("Experiment workflow changed after submission")
    entry = dict(id=uuid4().hex, created_at=datetime.now(timezone.utc).isoformat(),
                 batch_id=batch_id, index=index, verdict=verdict, note=note,
                 sampling=sampling_context(doc), context=context(doc), source_revision=batch["revision"], seed=batch["seed"],
                 parameters=job["params"], workflow_path=str(doc.path), revision=doc.revision,
                 outputs=job.get("outputs",{}), errors=job.get("errors",[]))
    _write_json_atomic(ROOT/(entry["id"]+".json"), entry, overwrite=False)
    return entry


def recall_comfyui_experience(workflow_path: str | None = None, keyword: str = "", limit: int = 10) -> dict:
    """Search prior assessments, ranking matching model names and node counts first."""
    target = context(WorkflowDocument.load(workflow_path)) if workflow_path else None
    matches = []
    for path in ROOT.glob("*.json"):
        item = _read_json(path)
        if keyword.casefold() not in str(item).casefold():
            continue
        ctx = item["context"]
        if target and target["models"] != ctx["models"]:
            continue
        item["same_node_counts"] = bool(target and target["nodes"] == ctx["nodes"])
        matches.append(item)
    matches.sort(key=lambda m:(m["same_node_counts"], m["created_at"]),reverse=True)
    return dict(total=len(matches), records=matches[:max(0,limit)],
                note="Model names are not version hashes. Inspect context before reusing parameters.")
