import argparse
import asyncio
import json
from typing import Any

from ..errors import run_with_errors
from .probe import probe_comfyui_workflow
from .progress import wait_for_job
from .jobs import submit_workflow, get_job


def _run(args: argparse.Namespace) -> int:
    if args.feature == "workflow-submit":
        result = submit_workflow(args.workflow, args.base_hash, args.object_info, args.lock, args.root)
    elif args.feature == "workflow-probe":
        result = probe_comfyui_workflow(args.workflow, args.node_ids, args.seed, args.save_latent,
                                        args.execute, args.vae_id, object_info_path=args.object_info)
        print(json.dumps(result, ensure_ascii=False))
        return int(result["status"] in ("blocked", "rejected"))
    elif args.wait:
        async def notify(event):
            print(json.dumps(event, ensure_ascii=False), flush=True)

        result = asyncio.run(wait_for_job(args.prompt_id, args.timeout, notify))
    else:
        result = get_job(args.prompt_id)
    print(json.dumps(result, ensure_ascii=False))
    return int(result.get("submitted") is False or result.get("state") in {"error", "failed", "interrupted", "timeout"})


def register(subparsers: Any) -> None:
    submit = subparsers.add_parser("workflow-submit", help="校验并提交 UI 工作流")
    submit.add_argument("--workflow", required=True)
    submit.add_argument("--base-hash")
    submit.add_argument("--object-info")
    submit.add_argument("--lock")
    submit.add_argument("--root")
    job = subparsers.add_parser("workflow-job", help="查询 ComfyUI 任务")
    job.add_argument("--prompt-id", required=True)
    job.add_argument("--wait", action="store_true")
    job.add_argument("--timeout", type=int, default=300)
    probe = subparsers.add_parser("workflow-probe", help="Decode selected intermediate outputs")
    probe.add_argument("--workflow", required=True)
    probe.add_argument("--node-ids", nargs="+", required=True)
    probe.add_argument("--seed", type=int, default=42)
    probe.add_argument("--save-latent", action="store_true")
    probe.add_argument("--execute", action="store_true")
    probe.add_argument("--vae-id")
    probe.add_argument("--object-info")
    for parser in (submit, job, probe):
        parser.set_defaults(handler=lambda args: run_with_errors(_run, args))
