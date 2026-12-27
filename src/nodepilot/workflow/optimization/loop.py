"""Bounded generation and review. Never resubmit on uncertain job state."""

import re
from pathlib import Path, PureWindowsPath
from time import monotonic

import anyio

from ..errors import WorkflowError
from ..execution.progress import wait_for_job
from ..execution import get_job, submit_workflow
from ..workflow_editor.document import WorkflowDocument
from ..workflow_editor.patch import prepare_patch
from ..workflow_editor.registry import NodeRegistry
from ..workflow_editor.validation import validate_document
from .history import RunHistory


def output_paths(outputs, root):
    paths = []
    for node in outputs.values():
        for item in node.get("images", []):
            if item.get("type") != "output":
                continue
            parts = [item.get("subfolder", ""), item.get("filename", "")]
            if any(not isinstance(p, str) or PureWindowsPath(p).anchor or ":" in p
                   or ".." in PureWindowsPath(p).parts for p in parts):
                raise WorkflowError("输出路径无效")
            path = root.joinpath(*parts).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                raise WorkflowError("输出图片不可用，请检查本地 ComfyUI 输出目录")
            paths.append(path)
    return paths


def review_outputs(graph, outputs):
    stages = {}
    for key, node in graph.items():
        prefix = node.get("inputs", {}).get("filename_prefix")
        if isinstance(prefix, str) and (match := re.fullmatch(r"NodePilot/stage([1-9][0-9]{0,8})", prefix)):
            stages[key] = int(match[1])
    if not stages:
        return outputs
    last = max(stages.values())
    return {key: value for key, value in outputs.items() if stages.get(str(key)) == last}


async def optimize(doc, run_dir, output_dir, goal, limit, timeout, schema, review):
    root = Path(output_dir).expanduser().resolve()
    if not root.is_dir() or not goal.strip() or not 1 <= timeout <= 3600:
        raise WorkflowError("需提供本地输出目录、优化目标和 1 至 3600 秒的单轮等待时间")
    registry = NodeRegistry.load(schema, False)
    errors = validate_document(doc, registry)
    if errors:
        return dict(status="blocked", errors=errors)
    history = RunHistory(run_dir, limit, goal)
    seen = []
    try:
        while len(seen) < limit:
            if doc.data in seen:
                return history.save("repeated_workflow")
            seen.append(doc.data)
            record = history.begin(doc)
            history.save("submitting")
            submitted = await anyio.to_thread.run_sync(
                submit_workflow, record["workflow_path"], doc.revision, schema)
            if not submitted.get("submitted"):
                return history.save("submission_failed", errors=submitted.get("errors", []))
            record["prompt_id"] = submitted["prompt_id"]
            history.save("waiting")

            last_save = 0.0

            async def on_progress(event):
                nonlocal last_save
                record["progress"] = event
                now = monotonic()
                if now - last_save >= 0.5 or event["event"] == "executing":
                    history.save("waiting")
                    last_save = now

            job = await wait_for_job(record["prompt_id"], timeout, on_progress, poll=get_job, clock=monotonic)
            if job["state"] == "timeout":
                return history.save("timeout")
            if job["state"] != "success":
                return history.save("job_failed", job_state=job["state"], errors=job.get("errors", []))
            outputs = job.get("outputs", {})
            # Compare finished images only, regardless of the execution order.
            paths = output_paths(review_outputs(doc.data, outputs), root)
            if not paths:
                return history.save("no_output")
            image = await anyio.to_thread.run_sync(history.capture, paths)
            best = history.report["best"]
            history.save("reviewing")
            result = await review(image, record, best["image_path"] if best else None)
            state = result["status"]
            record["review"] = {k: result[k] for k in ("status", "feedback", "errors", "reason", "tool", "arguments", "required")
                                if k in result}
            if state not in {"keep", "preview"}:
                return history.save(state)
            preference = result["feedback"].get("preference") if best else "current"
            if not preference:
                return history.save("comparison_required")
            history.compare(preference)
            if preference != "current":
                return history.save("no_improvement")
            if state == "keep" or len(seen) == limit:
                return history.save("accepted" if state == "keep" else "limit_reached")
            if WorkflowDocument.load(record["workflow_path"]).revision != doc.revision:
                return history.save("stale")
            doc, changes, errors = prepare_patch(doc, result["arguments"]["operations"], registry)
            if errors:
                return history.save("blocked", errors=errors)
            record["changes"] = changes
    except (OSError, WorkflowError) as exc:
        return history.save("failed", reason=str(exc))
    except anyio.get_cancelled_exc_class():
        history.save("interrupted")
        raise
