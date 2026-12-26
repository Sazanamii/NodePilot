import argparse
import json
from typing import Any

from pydantic import ValidationError

from ..errors import WorkflowError, run_with_errors
from .plan import Intent, plan_sdxl_workflow


def _run(args: argparse.Namespace) -> int:
    try:
        intent = Intent.model_validate_json(args.intent)
    except ValidationError as exc:
        raise WorkflowError(str(exc)) from exc
    result = plan_sdxl_workflow(intent, args.checkpoint, args.lora, args.pose_image,
                                args.pose_model, object_info_path=args.object_info, auto_match=args.auto_match)
    print(json.dumps(result, ensure_ascii=False))
    return int(result["status"] != "ready")


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser("workflow-plan", help="预检 SDXL 组合方案，不写画布")
    parser.add_argument("--intent", required=True, help="结构化需求 JSON")
    parser.add_argument("--auto-match", action="store_true")
    for name in ("checkpoint", "lora", "pose-image", "pose-model", "object-info"):
        parser.add_argument("--" + name)
    parser.set_defaults(handler=lambda args: run_with_errors(_run, args))
