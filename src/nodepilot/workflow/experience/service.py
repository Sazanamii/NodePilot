"""Local, evidence-linked decisions. Never rewrite global sampling defaults."""
from collections import Counter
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
                 context=context(doc), source_revision=batch["revision"], seed=batch["seed"],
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
