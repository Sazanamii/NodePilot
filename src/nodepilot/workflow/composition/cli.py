import argparse
import json
from pathlib import Path
from typing import Any

from ..errors import WorkflowError, run_with_errors
from .region import compose_comfyui_region_repair
from .builder import compose_sdxl_workflow


def _run(args: argparse.Namespace) -> int:
    options = {}
    for path in args.part:
        try:
            part = json.loads(path.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            raise WorkflowError(f"无法解析参数文件 {path}") from exc
        if not isinstance(part, dict):
            raise WorkflowError(f"{path} 需要是参数对象")
        for key, value in part.items():
            if key in options:
                raise WorkflowError(f"重复设置参数 {key}")
            options[key] = value
    for key in ("preset", "presets_path", "refine_preset"):
        value = getattr(args, key)
        if value is not None:
            options[key] = value
    for key in ("agent_params", "user_params", "refine_agent_params", "refine_user_params"):
        value = getattr(args, key)
        if value is not None:
            current = options.get(key, {})
            if not isinstance(current, dict) or not isinstance(value, dict):
                raise WorkflowError(f"{key} 必须是 JSON 对象")
            options[key] = {**current, **value}
    try:
        result = compose_sdxl_workflow(args.workflow, seed=args.seed,
                                       object_info_path=args.object_info, **options)
    except (TypeError, AttributeError) as exc:
        raise WorkflowError(f"请检查组合参数 {exc}") from exc
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["success"] else 1


def _repair(args):
    result = compose_comfyui_region_repair(
        args.image, args.checkpoint, args.prompt, args.box, args.workflow,
        negative=args.negative, seed=args.seed, denoise=args.denoise, feather=args.feather,
        apply=args.apply, image_hash=args.image_hash, object_info_path=args.object_info)
    print(json.dumps(result, ensure_ascii=False))
    return int(result["status"] == "blocked")


def register(subparsers: Any) -> None:
    repair = subparsers.add_parser("workflow-region-repair", help="Build a pixel-space crop repair")
    for name in ("image", "checkpoint", "prompt", "workflow"):
        repair.add_argument("--" + name, required=True)
    repair.add_argument("--box", type=float, nargs=4, required=True)
    repair.add_argument("--negative", default="")
    repair.add_argument("--seed", type=int, default=42)
    repair.add_argument("--denoise", type=float, default=.35)
    repair.add_argument("--feather", type=int, default=24)
    repair.add_argument("--object-info")
    repair.add_argument("--image-hash")
    repair.add_argument("--apply", action="store_true")
    repair.set_defaults(handler=lambda args: run_with_errors(_repair, args))

    parser = subparsers.add_parser("workflow-compose", help="按需组合 SDXL 工作流")
    parser.add_argument("--workflow", required=True, help="JSON filename in ComfyUI workflows or explicit path")
    parser.add_argument("--part", action="append", type=Path, required=True)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--object-info")
    parser.add_argument("--presets-path", help="指定 YAML 预设文件")
    parser.add_argument("--preset", help="首轮预设名称，默认按场景选择")
    parser.add_argument("--refine-preset", help="二次采样预设名称")
    for flag in ("agent-params", "user-params", "refine-agent-params", "refine-user-params"):
        parser.add_argument("--" + flag, type=json.loads, metavar="JSON", help="采样参数覆盖对象")
    parser.set_defaults(handler=lambda args: run_with_errors(_run, args))
