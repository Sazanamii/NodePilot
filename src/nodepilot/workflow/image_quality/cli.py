import json

from ..errors import run_with_errors
from .analysis import inspect_comfyui_images


def _run(args):
    result = inspect_comfyui_images(args.images, args.min_width, args.min_height, args.role)
    print(json.dumps(result, ensure_ascii=False))
    return int(not result["valid"])


def register(subparsers):
    parser = subparsers.add_parser("image-quality", help="本地检查图片文件和画质指标")
    parser.add_argument("images", nargs="+")
    parser.add_argument("--min-width", type=int, default=0)
    parser.add_argument("--min-height", type=int, default=0)
    parser.add_argument("--role", choices=("auto", "output", "pose", "mask", "input"), default="auto")
    parser.set_defaults(handler=lambda args: run_with_errors(_run, args))
