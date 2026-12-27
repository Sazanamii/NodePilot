import json

from ..errors import run_with_errors
from .canvas_batch import batch_generate_comfyui


def _run(args):
    result = batch_generate_comfyui(args.tab, args.base_hash, args.batch_count, args.batch_size,
                                    args.seed_mode, args.execute, args.object_info_path)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] in ("preview", "queued") else 1


def register(subparsers):
    from ..json_cli import register_commands
    from .tracking import (list_comfyui_batches, get_comfyui_batch_status,
                           cancel_comfyui_batch, retry_failed_generations)
    register_commands(subparsers, list_comfyui_batches, get_comfyui_batch_status,
                      cancel_comfyui_batch, retry_failed_generations)
    parser = subparsers.add_parser("canvas-batch", help="Preview or queue native ComfyUI rounds")
    parser.add_argument("--tab", required=True)
    parser.add_argument("--base-hash", required=True)
    parser.add_argument("--batch-count", type=int, required=True)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--seed-mode", default="randomize")
    parser.add_argument("--object-info-path")
    parser.add_argument("--execute", action="store_true")
    parser.set_defaults(handler=lambda args: run_with_errors(_run, args))
