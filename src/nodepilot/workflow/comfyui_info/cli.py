import argparse
import json
import sys
from typing import Any

from .snapshot import SNAPSHOT_JSON, ComfyUIInfoError
from .query import query_comfyui_info


def _format_summary_text(view: dict[str, Any]) -> str:
    summary = view["summary"]
    state = "缓存复用" if view["snapshot_state"] == "reused" else "重新扫描"
    lines = [
        f"ComfyUI 目录: {view['comfyui_root'] or '未找到'}",
        f"快照时间: {view['generated_at']}",
        f"数据来源: {state}",
        f"插件: {summary['plugins']}（启用 {summary['enabled_plugins']}）",
        f"底模: {summary['base_models']}",
        f"LoRA: {summary['loras']}",
    ]
    lines.extend(f"{k}: {summary[k]} ({v})" for k, v in view["model_status"].items())
    if view["snapshot"]:
        lines.append(f"快照: {view['snapshot']}")
    if view["warnings"]:
        lines.append("警告:")
        lines.extend(f"  - {warning}" for warning in view["warnings"])
    return "\n".join(lines)


def _format_compact_text(view: dict[str, Any]) -> str:
    lines = [
        f"ComfyUI 目录: {view['comfyui_root']}",
        f"快照时间: {view['generated_at']}",
    ]
    if view["keyword"]:
        lines.append(f"关键词: {view['keyword']}")
    lines.append(f"插件 ({len(view['plugins'])}):")
    if view["plugins"]:
        for plugin in view["plugins"]:
            state = "启用" if plugin["enabled"] else "禁用"
            version = f" v{plugin['version']}" if plugin["version"] else ""
            lines.append(f"  [{state}] {plugin['name']}{version}")
    else:
        lines.append("  未发现")
    for title, key in (("底模", "base_models"), ("LoRA", "loras")) + tuple((k, k) for k in view["model_status"]):
        lines.append(f"\n{title} ({len(view['models'][key])}):")
        if view["models"][key]:
            lines.extend(f"  {path}" for path in view["models"][key])
        else:
            lines.append("  未发现")
    if view["warnings"]:
        lines.append("\n警告:")
        lines.extend(f"  - {warning}" for warning in view["warnings"])
    return "\n".join(lines)


def configure_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--root",
        help="ComfyUI 根目录；也可通过 COMFYUI_ROOT 环境变量设置",
    )
    parser.add_argument(
        "--cached",
        action="store_true",
        help=f"优先复用 {SNAPSHOT_JSON}；不可用或根目录不匹配时重新扫描",
    )
    detail = parser.add_mutually_exclusive_group()
    detail.add_argument(
        "--summary",
        dest="detail",
        action="store_const",
        const="summary",
        help="只输出数量、时间、根目录和警告（默认）",
    )
    detail.add_argument(
        "--compact",
        dest="detail",
        action="store_const",
        const="compact",
        help="直接输出分类清单，不包含摘要和重复绝对路径",
    )
    detail.add_argument(
        "--full",
        dest="detail",
        action="store_const",
        const="full",
        help="完整报告保存到本地文件，屏幕只返回文件路径",
    )
    parser.set_defaults(detail="summary")
    parser.add_argument(
        "--keyword",
        help="仅用于 --compact：按插件名或模型文件名筛选，不区分大小写",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="输出紧凑 JSON，便于 Agent 或其他程序处理",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="扫描或复用本地 ComfyUI 环境快照，默认只输出摘要"
    )
    configure_parser(parser)
    return parser


def run(args: argparse.Namespace) -> int:
    try:
        view = query_comfyui_info(
            root=args.root,
            cached=args.cached,
            detail=args.detail,
            keyword=args.keyword,
        )
        serialized = json.dumps(view, ensure_ascii=False, separators=(",", ":"))
    except (ComfyUIInfoError, OSError) as error:
        print(f"错误: {error}", file=sys.stderr)
        return 2

    if args.detail == "full":
        print(serialized if args.json else view["message"])
        return 0 if view["path"] else 1
    if args.json:
        print(serialized)
    elif args.detail == "summary":
        print(_format_summary_text(view))
    else:
        print(_format_compact_text(view))
        state_text = "缓存复用" if view["snapshot_state"] == "reused" else "重新扫描"
        print(f"\n数据来源: {state_text}")
    return 0 if view["comfyui_root"] is not None else 1


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "comfyui-info",
        help="扫描或复用本地 ComfyUI 环境快照",
        description="扫描或复用本地 ComfyUI 环境快照，默认只输出摘要",
    )
    configure_parser(parser)
    parser.set_defaults(handler=run)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    return run(args)
