import argparse
import json
import sys
from typing import Any

from .templates import TEMPLATES, list_lora_templates, plan_lora_training
from .jobs import start_lora_training, get_lora_job


def _run(args: argparse.Namespace) -> int:
    try:
        if args.feature == "lora-templates":
            result = list_lora_templates()
        elif args.feature == "lora-job":
            result = get_lora_job(args.job_id)
        else:
            action = start_lora_training if args.feature == "lora-start" else plan_lora_training
            result = action(args.template, args.output_name)
        print(json.dumps(result, ensure_ascii=False))
        return int(result.get("state") == "error")
    except (OSError, ValueError, KeyError) as exc:
        print(exc, file=sys.stderr)
        return 2


def register(subparsers: Any) -> None:
    for name in ("lora-templates", "lora-plan", "lora-start", "lora-job"):
        parser = subparsers.add_parser(name)
        if name == "lora-job":
            parser.add_argument("--job-id", required=True)
        elif name != "lora-templates":
            parser.add_argument("--template", required=True, choices=TEMPLATES)
            parser.add_argument("--output-name", required=True)
        parser.set_defaults(handler=_run)
