import json

from ..errors import run_with_errors
from .lock import lock_comfyui_dependencies, verify_comfyui_dependencies


def _run(args):
    options = dict(root=args.root, object_info_path=args.object_info, refresh=args.refresh)
    if args.feature == "workflow-lock":
        result = lock_comfyui_dependencies(args.workflow, args.lock, hash_files=args.hash_files, **options)
    else:
        result = verify_comfyui_dependencies(args.workflow, args.lock, **options)
    print(json.dumps(result, ensure_ascii=False))
    return int(result["status"] not in {"match", "created"})


def register(subparsers):
    for name in ("workflow-lock", "workflow-verify"):
        parser = subparsers.add_parser(name, help="记录或核对工作流依赖")
        parser.add_argument("--workflow", required=True)
        parser.add_argument("--lock")
        parser.add_argument("--root")
        parser.add_argument("--object-info")
        parser.add_argument("--refresh", action="store_true")
        if name == "workflow-lock":
            parser.add_argument("--hash-files", action="store_true")
        parser.set_defaults(handler=lambda args: run_with_errors(_run, args))
