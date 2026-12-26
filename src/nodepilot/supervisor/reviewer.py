from dataclasses import asdict
from typing import Any

from .classifier import classify
from .context import Issue, Workflow
from .dispatcher import dispatch
from .recovery import MAX_RETRIES, recovery_plan


def _inspect(workflow: Workflow, result: dict[str, Any]) -> tuple[str, list[Issue]]:
    errors = result.get("errors")
    if isinstance(errors, list) and errors:
        return "needs_review", [Issue.from_error(error) for error in errors]
    if result.get("blockers"):
        return "needs_review", [Issue.from_error(error) for error in result["blockers"]]
    state = result.get("state")
    if state in ("error", "failed", "interrupted") or result.get("error"):
        detail = result.get("error") or result.get("messages") or result.get("log_tail") or state
        return "needs_review", [Issue("job_failed", str(detail)[-500:])]
    if result.get("success") is False or result.get("submitted") is False:
        return "needs_review", [Issue.from_error(result)]
    if workflow == "connections" and isinstance(result.get("gaps"), list):
        issues = [
            Issue(str(gap.get("reason", "missing_link")), "必填端口仍未连接",
                  str(gap.get("node_id", "")), str(gap.get("field", "")))
            for gap in result["gaps"] if isinstance(gap, dict) and not gap.get("applied")
        ]
        if issues:
            return "needs_review", issues
        if result.get("remaining_count") == 0 and result.get("valid") is not False:
            return "passed", []
    if result.get("valid") is False:
        return "needs_review", [Issue("incomplete_draft", "工作流尚未通过严格校验")]
    if state == "unknown":
        return "needs_review", [Issue("unknown_job", "未找到任务记录")]
    if state in ("running", "pending") or result.get("submitted") is True:
        return "waiting", []
    if workflow == "lora_training" and result.get("job_id") and state is None:
        return "waiting", []
    if workflow == "comfyui_info" and "comfyui_root" in result:
        if not result["comfyui_root"]:
            return "needs_review", [Issue("missing_root", "未定位 ComfyUI 根目录")]
        return "passed", []
    if state == "success" or result.get("valid") is True or result.get("success") is True:
        return "passed", []
    if result.get("code") or result.get("message"):
        return "needs_review", [Issue.from_error(result)]
    return "needs_review", [Issue("unknown_result", "没有可识别的任务状态")]


def review_workflow_result(
    workflow: Workflow, result: dict[str, Any], retry_count: int = 0
) -> dict[str, Any]:
    """Review a validation, patch, inventory or job result. Return suggested routes
    for the calling agent. No model calls, file edits, job submission or automatic
    retries. Pass the number of repairs already attempted for this task.
    """
    if type(retry_count) is not int or retry_count < 0:
        raise ValueError("retry_count 必须是非负整数")
    status, issues = _inspect(workflow, result)
    findings = []
    for issue in issues:
        category = classify(workflow, issue)
        plan = recovery_plan(dispatch(category), retry_count)
        findings.append({**asdict(issue), "category": category, "recovery": plan})
    if any(item["recovery"]["strategy"] == "manual" for item in findings):
        status = "manual"
    return {
        "workflow": workflow,
        "status": status,
        "retry_count": retry_count,
        "max_retries": MAX_RETRIES,
        "context": {k: result[k] for k in ("workflow_path", "output_path", "revision", "output_revision",
                                          "prompt_id", "job_id") if k in result},
        "findings": findings,
    }
