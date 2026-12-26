import json

from ..errors import run_with_errors
from .history import get_optimization_history


def _run(args):
    print(json.dumps(get_optimization_history(args.run_dir), ensure_ascii=False))
    return 0


def register(subparsers):
    parser = subparsers.add_parser("optimization-history", help="读取迭代记录和最佳图片对应的画布")
    parser.add_argument("--run-dir", required=True)
    parser.set_defaults(handler=lambda args: run_with_errors(_run, args))
