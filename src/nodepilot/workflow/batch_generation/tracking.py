"""Durable batch receipts shared by native queue and experiment jobs."""
from collections import Counter
from functools import wraps
from threading import RLock
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from ...runtime.execution.guard import before_submit
from ..errors import WorkflowError
from ..execution.client import _request
from ..execution.diagnostics import execution_errors
from ..workflow_editor.storage import _read_json, _write_json_atomic

ROOT = Path(".nodepilot/batches")


_lock = RLock()


def serialized(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        with _lock:
            return fn(*args, **kwargs)
    return run


def path_for(batch_id):
    return ROOT / (UUID(batch_id).hex + ".json")


def start_batch(count, kind, **metadata):
    record = dict(batch_id=uuid4().hex, created_at=datetime.now(timezone.utc).isoformat(),
                  requested=count, kind=kind, jobs=[], **metadata)
    save(record)
    return record


def save(record):
    _write_json_atomic(path_for(record["batch_id"]), record)


def list_comfyui_batches(limit: int = 20) -> dict:
    """List local receipts, newest first. Use get_comfyui_batch_status for live counts."""
    files = sorted(ROOT.glob("*.json"), key=lambda p: p.stat().st_ctime_ns, reverse=True)
    return dict(batches=[{k:v for k,v in _read_json(p).items() if k != "jobs"}
                         for p in files[:max(0, limit)]])


def recover_rounds(record):
    """Recover tagged rounds after the bridge request timed out or disconnected."""
    queue = _request("/queue")
    rows = queue["queue_running"] + queue["queue_pending"]
    for entry in _request("/history?max_items=500").values():
        if entry.get("prompt"):
            rows.append(entry["prompt"])
    known = {job["prompt_id"] for job in record["jobs"]}
    for row in sorted(rows, key=lambda r:r[0]):
        if len(row) < 4 or row[1] in known or not isinstance(row[3],dict):
            continue
        workflow = (row[3].get("extra_pnginfo") or {}).get("workflow") or {}
        if (workflow.get("extra") or {}).get("nodepilot_batch_id") != record["batch_id"]:
            continue
        seeds = {k:n["inputs"][field] for k,n in row[2].items()
                 for field in ("seed","noise_seed") if type(n["inputs"].get(field)) is int}
        record["jobs"].append(dict(prompt_id=row[1], seeds=seeds, state="unknown"))
        known.add(row[1])
        if len(known) >= record["requested"]:
            break


def refresh(record):
    if record["kind"] == "canvas" and len(record["jobs"]) < (record.get("queued_rounds") or record["requested"]):
        recover_rounds(record)
    active = [j for j in record["jobs"] if j["state"] not in ("success","error","interrupted","cancelled","rejected")]
    if active:
        queue = _request("/queue")
        states = {r[1]:state for state in ("running","pending") for r in queue["queue_"+state]}
        for job in active:
            pid = job.get("prompt_id")
            if not pid:
                continue
            if pid in states:
                job["state"] = states[pid]
                continue
            item = _request("/history/" + str(UUID(pid))).get(pid)
            if not item:
                job["state"] = "unknown"
                continue
            status = item.get("status", {})
            errors = execution_errors(status)
            messages = status.get("messages", [])
            times = [v["timestamp"] for _,v in messages if isinstance(v, dict) and "timestamp" in v]
            job.update(state=status.get("status_str","unknown"), errors=errors,
                       outputs=item.get("outputs", {}))
            if errors:
                job["state"] = "interrupted" if errors[-1]["code"] == "interrupted" else "error"
            if len(times) >= 2:
                job["duration_ms"] = times[-1] - times[0]
            job["cached_nodes"] = [n for t,v in messages if t == "execution_cached" for n in v.get("nodes", [])]
        save(record)
    return record


@serialized
def get_comfyui_batch_status(batch_id: str, update: bool = True) -> dict:
    """Return round IDs, seeds, outputs, failures and timings. update=false works offline."""
    record = _read_json(path_for(batch_id))
    if update:
        refresh(record)
    jobs = record["jobs"]
    files = [dict(file=f, prompt_id=j["prompt_id"], node_id=k)
             for j in jobs if j["state"] == "success" for k,out in j.get("outputs",{}).items()
             for f in out.get("images",[]) if f.get("type") == "output"]
    unique = {(x["file"].get("subfolder"), x["file"].get("filename")) for x in files}
    return dict(record, counts=dict(Counter(j["state"] for j in jobs)),
                untracked=record["requested"]-len(jobs), outputs=files, distinct_images=len(unique))


@serialized
def cancel_comfyui_batch(batch_id: str, execute: bool = False) -> dict:
    """Preview or remove only pending prompts from this batch. Running jobs continue."""
    record = refresh(_read_json(path_for(batch_id)))
    ids = [j["prompt_id"] for j in record["jobs"] if j["state"] == "pending"]
    if execute and ids:
        _request("/queue", {"delete":ids})
        refresh(record)
        for j in record["jobs"]:
            if j.get("prompt_id") in ids and j["state"] == "unknown":
                j["state"] = "cancelled"
        save(record)
    return dict(requested=ids, status="requested" if execute else "preview")


@serialized
def retry_failed_generations(batch_id: str, execute: bool = False) -> dict:
    """Preview or retry confirmed failed jobs once from server history as a new batch."""
    record = refresh(_read_json(path_for(batch_id)))
    failed = [j for j in record["jobs"] if j["state"] == "error" and not j.get("retry_batch")]
    if not execute or not failed:
        return dict(status="preview", failed=[j["prompt_id"] for j in failed])
    new = start_batch(len(failed), "retry", parent=batch_id)
    for job in failed:
        pid = str(UUID(job["prompt_id"]))
        item = _request("/history/"+pid).get(pid)
        if not item or item["status"]["status_str"] != "error":
            continue
        row = item["prompt"]
        extra = row[3].get("extra_pnginfo") or {}
        if isinstance(extra.get("workflow"), dict):
            (extra["workflow"].get("extra") or {}).pop("nodepilot_batch_id", None)
        job["retry_batch"] = new["batch_id"]
        save(record)
        attempt = dict(state="unknown", source=pid, seeds=job.get("seeds",{}))
        new["jobs"].append(attempt)
        save(new)
        try:
            before_submit("retry", batch_id=new["batch_id"])
            reply = _request("/prompt", dict(prompt=row[2], extra_data={"extra_pnginfo":extra}))
        except WorkflowError as exc:
            attempt["reason"] = str(exc)
            save(new)
            break
        attempt.update(prompt_id=reply.get("prompt_id"), state="pending" if reply.get("prompt_id") else "rejected")
        save(new)
    return new
