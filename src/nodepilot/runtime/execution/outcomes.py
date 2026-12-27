"""Interpret external tool results without submitting additional work."""

import hashlib

from ..contracts import Outcome


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def outcome_for(data):
    jobs = data.get("jobs") or data.get("rounds") or []
    jobs = [j for j in jobs if isinstance(j, dict)] if isinstance(jobs, list) else []
    ids = [data.get("prompt_id")] + [j.get("prompt_id") for j in jobs]
    status = data.get("status", data.get("state"))
    goal_met = status in ("accepted",) or data.get("goal_met") is True
    if status in ("unknown", "timeout", "interrupted") or any(
        j.get("state") == "unknown" for j in jobs
    ):
        state = "unknown"
    elif status in ("cancelled", "disabled", "preview", "client_required"):
        state = "cancelled"
    elif status in ("no_improvement", "repeated_workflow"):
        state = "no_improvement"
    elif (
        status
        in (
            "failed",
            "error",
            "blocked",
            "partial",
            "rejected",
            "stale",
            "no_output",
            "comparison_required",
            "submission_failed",
            "sampling_failed",
            "job_failed",
        )
        or data.get("submitted") is False
    ):
        state = "failed"
    else:
        state = "success"
    errors = data.get("errors")
    codes = (
        sorted(
            ":".join(str(error.get(k, "")) for k in ("node_id", "field", "code"))
            for error in errors
            if isinstance(error, dict)
        )
        if isinstance(errors, list)
        else []
    )
    fingerprint = digest("\n".join(codes)) if codes else None
    if fingerprint is None and isinstance(data.get("reason"), str) and data["reason"]:
        fingerprint = digest(data["reason"])
    revision = data.get("revision")
    if not isinstance(revision, str):
        best = data.get("best")
        revision = best.get("revision") if isinstance(best, dict) else None
    return Outcome(
        state=state,
        prompt_ids=tuple(dict.fromkeys(i for i in ids if isinstance(i, str) and i)),
        workflow_revision=revision if isinstance(revision, str) else None,
        repair_fingerprint=data.get("repair_fingerprint")
        if isinstance(data.get("repair_fingerprint"), str)
        else None,
        goal_met=goal_met,
        error_fingerprint=fingerprint if state == "failed" else None,
        batch_id=data.get("batch_id") if isinstance(data.get("batch_id"), str) else None,
        job_id=data.get("job_id") if isinstance(data.get("job_id"), str) else None,
    )


TERMINAL_STATES = {"success", "error", "interrupted", "cancelled", "rejected"}


def confirmation(tool, data):
    """Map a terminal read result to an Outcome with its external business IDs."""
    if not isinstance(data, dict):
        return None
    if tool in ("get_comfyui_job", "wait_comfyui_job"):
        prompt_id, state = data.get("prompt_id"), data.get("state")
        if not isinstance(prompt_id, str) or not prompt_id or state not in TERMINAL_STATES:
            return None
        mapped = (
            "success" if state == "success" else "cancelled" if state == "cancelled" else "failed"
        )
        return Outcome(state=mapped, prompt_ids=(prompt_id,))
    if tool == "get_comfyui_batch_status":
        batch_id, jobs = data.get("batch_id"), data.get("jobs")
        if not isinstance(batch_id, str) or not batch_id or not isinstance(jobs, list) or not jobs:
            return None
        if data.get("untracked", 0) not in (0, None) or data.get("requested", len(jobs)) != len(
            jobs
        ):
            return None
        states = [job.get("state") if isinstance(job, dict) else None for job in jobs]
        if any(state not in TERMINAL_STATES for state in states):
            return None
        if all(state == "success" for state in states):
            state = "success"
        elif all(state == "cancelled" for state in states):
            state = "cancelled"
        else:
            state = "failed"
        prompt_ids = tuple(
            job["prompt_id"] for job in jobs if isinstance(job.get("prompt_id"), str)
        )
        if len(set(prompt_ids)) != len(prompt_ids) or any(
            not job.get("prompt_id") and job["state"] != "rejected" for job in jobs
        ):
            return None
        return Outcome(state=state, batch_id=batch_id, prompt_ids=prompt_ids)
    if tool == "get_lora_job":
        job_id, state = data.get("job_id"), data.get("state")
        if not isinstance(job_id, str) or state not in ("success", "error", "cancelled"):
            return None
        mapped = (
            "success" if state == "success" else "cancelled" if state == "cancelled" else "failed"
        )
        return Outcome(state=mapped, job_id=job_id)
    return None
