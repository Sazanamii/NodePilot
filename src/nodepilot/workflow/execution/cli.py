import argparse
import json
from typing import Any

from ..errors import run_with_errors
from .jobs import submit_workflow, get_job


def _run(args: argparse.Namespace) -> int:
    result = (get_job(args.prompt_id) if args.feature == "workflow-job"
              else submit_workflow(args.workflow, args.base_hash, args.object_info, args.lock, args.root))
    print(json.dumps(result, ensure_ascii=False))
    return int(result.get("submitted") is False or result.get("state") in {"error", "failed", "interrupted"})


def register(subparsers: Any) -> None:
    submit = subparsers.add_parser("workflow-submit", help="校验并提交 UI 工作流")
    submit.add_argument("--workflow", required=True)
    submit.add_argument("--base-hash")
    submit.add_argument("--object-info")
    submit.add_argument("--lock")
    submit.add_argument("--root")
    job = subparsers.add_parser("workflow-job", help="查询 ComfyUI 任务")
    job.add_argument("--prompt-id", required=True)
    for parser in (submit, job):
        parser.set_defaults(handler=lambda args: run_with_errors(_run, args))
