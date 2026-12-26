import argparse
import json
import shutil
from pathlib import Path

from ..errors import WorkflowError, run_with_errors
from .client import get_comfyui_canvas


def _run(args):
    if args.install_root:
        root = Path(args.install_root).resolve()
        target = root / "custom_nodes" / "nodepilot_bridge"
        if not (root / "main.py").is_file() or not target.parent.is_dir() or target.exists():
            raise WorkflowError("请检查 ComfyUI 根目录，已有扩展不会被覆盖")
        shutil.copytree(Path(__file__).parent / "custom_nodes" / "nodepilot_bridge", target,
                        ignore=shutil.ignore_patterns("__pycache__"))
        result = dict(installed=str(target), restart_required=True)
    else:
        result = get_comfyui_canvas(args.node_id, args.tab, args.out)
    print(json.dumps(result, ensure_ascii=False))
    return 0


def register(subparsers):
    parser = subparsers.add_parser("canvas", help="读取当前画布或安装本机桥接扩展")
    for name in ("install-root", "node-id", "tab", "out"):
        parser.add_argument("--" + name)
    parser.set_defaults(handler=lambda args: run_with_errors(_run, args))
