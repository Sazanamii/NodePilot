import argparse
import json
import os
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MODEL_EXTENSIONS = {
    ".bin",
    ".ckpt",
    ".gguf",
    ".pt",
    ".pth",
    ".safetensors",
}
BASE_MODEL_DIRECTORIES = ("checkpoints", "diffusion_models", "unet")
SNAPSHOT_DIRECTORY = Path(".nodepilot")
SNAPSHOT_JSON = SNAPSHOT_DIRECTORY / "comfyui-info.json"
SNAPSHOT_MARKDOWN = SNAPSHOT_DIRECTORY / "comfyui-info.md"


class ComfyUIInfoError(Exception):
    pass


def _is_comfyui_root(path: Path) -> bool:
    return path.is_dir() and (path / "main.py").is_file()


def find_comfyui_root(root: str | Path | None = None) -> tuple[Path | None, str]:
    if root is not None:
        candidate = Path(root).expanduser()
        if not candidate.is_dir():
            raise ComfyUIInfoError(f"ComfyUI 目录不存在: {candidate}")
        return candidate.resolve(), "argument"

    environment_root = os.environ.get("COMFYUI_ROOT")
    if environment_root:
        candidate = Path(environment_root).expanduser()
        if not candidate.is_dir():
            raise ComfyUIInfoError(
                f"COMFYUI_ROOT 指向的目录不存在: {candidate}"
            )
        return candidate.resolve(), "environment"

    project_root = Path(__file__).resolve().parents[3]
    candidates = [
        Path.cwd(),
        project_root / "ComfyUI",
        project_root.parent / "ComfyUI",
        Path.home() / "ComfyUI",
        Path.home() / "Documents" / "ComfyUI",
    ]
    if os.name == "nt":
        for drive in ("C:/", "D:/", "E:/"):
            candidates.extend(
                [
                    Path(drive) / "ComfyUI",
                    Path(drive) / "ComfyUI_windows_portable" / "ComfyUI",
                ]
            )

    seen: set[str] = set()
    for candidate in candidates:
        key = os.path.normcase(str(candidate))
        if key in seen:
            continue
        seen.add(key)
        if _is_comfyui_root(candidate):
            return candidate.resolve(), "auto"
    return None, "not_found"


def _read_plugin_metadata(
    plugin_path: Path, warnings: list[str]
) -> tuple[str | None, str | None]:
    pyproject_path = plugin_path / "pyproject.toml"
    if not pyproject_path.is_file():
        return None, None
    try:
        with pyproject_path.open("rb") as file:
            metadata = tomllib.load(file)
    except (OSError, tomllib.TOMLDecodeError) as error:
        warnings.append(f"无法读取插件元数据 {pyproject_path}: {error}")
        return None, None

    project = metadata.get("project", {})
    comfy = metadata.get("tool", {}).get("comfy", {})
    display_name = comfy.get("DisplayName") or project.get("name")
    version = project.get("version")
    return display_name, str(version) if version is not None else None


def scan_plugins(root: Path, warnings: list[str]) -> list[dict[str, Any]]:
    custom_nodes = root / "custom_nodes"
    if not custom_nodes.is_dir():
        warnings.append(f"插件目录不存在: {custom_nodes}")
        return []
    plugins: list[dict[str, Any]] = []
    try:
        entries = sorted(
            custom_nodes.iterdir(), key=lambda path: path.name.casefold()
        )
    except OSError as error:
        warnings.append(f"无法读取插件目录 {custom_nodes}: {error}")
        return []

    for entry in entries:
        if entry.name in {"__pycache__", ".git"}:
            continue
        is_directory = entry.is_dir()
        is_python_plugin = entry.is_file() and (
            entry.name.endswith(".py") or entry.name.endswith(".py.disabled")
        )
        if not is_directory and not is_python_plugin:
            continue

        enabled = not entry.name.endswith(".disabled")
        display_name, version = (None, None)
        if is_directory and enabled:
            display_name, version = _read_plugin_metadata(entry, warnings)
        plugins.append(
            {
                "name": entry.name[: -len(".disabled")]
                if not enabled
                else entry.name,
                "display_name": display_name,
                "path": str(entry),
                "kind": "directory" if is_directory else "file",
                "enabled": enabled,
                "version": version,
            }
        )
    return plugins


def _scan_model_directory(
    models_root: Path, category: str, warnings: list[str]
) -> list[dict[str, Any]]:
    directory = models_root / category
    if not directory.is_dir():
        return []
    models: list[dict[str, Any]] = []
    for current_directory, directory_names, file_names in os.walk(
        directory, followlinks=False
    ):
        directory_names[:] = sorted(
            name
            for name in directory_names
            if name not in {".git", "__pycache__"}
        )
        current_path = Path(current_directory)
        for file_name in sorted(file_names, key=str.casefold):
            file_path = current_path / file_name
            if file_path.suffix.lower() not in MODEL_EXTENSIONS:
                continue
            try:
                size_bytes = file_path.stat().st_size
            except OSError as error:
                warnings.append(f"无法读取模型文件 {file_path}: {error}")
                continue
            models.append(
                {
                    "name": file_name,
                    "category": category,
                    "relative_path": file_path.relative_to(models_root).as_posix(),
                    "path": str(file_path),
                    "size_bytes": size_bytes,
                }
            )
    return models


def scan_models(root: Path, warnings: list[str]) -> dict[str, list[dict[str, Any]]]:
    models_root = root / "models"
    if not models_root.is_dir():
        warnings.append(f"模型目录不存在: {models_root}")
        return {"base_models": [], "loras": []}

    base_models: list[dict[str, Any]] = []
    for category in BASE_MODEL_DIRECTORIES:
        base_models.extend(_scan_model_directory(models_root, category, warnings))
    loras = _scan_model_directory(models_root, "loras", warnings)
    base_models.sort(key=lambda model: model["relative_path"].casefold())
    loras.sort(key=lambda model: model["relative_path"].casefold())
    return {"base_models": base_models, "loras": loras}


def collect_comfyui_info(
    root: str | Path | None = None,
) -> dict[str, Any]:
    comfyui_root, root_source = find_comfyui_root(root)
    warnings: list[str] = []
    if comfyui_root is None:
        plugins: list[dict[str, Any]] = []
        models: dict[str, list[dict[str, Any]]] = {
            "base_models": [],
            "loras": [],
        }
        warnings.append("未找到 ComfyUI 目录；请使用 --root 或设置 COMFYUI_ROOT")
    else:
        if not _is_comfyui_root(comfyui_root):
            warnings.append(f"目录中缺少 main.py，可能不是 ComfyUI 根目录: {comfyui_root}")
        plugins = scan_plugins(comfyui_root, warnings)
        models = scan_models(comfyui_root, warnings)

    return {
        "schema_version": 2,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "comfyui_root": str(comfyui_root) if comfyui_root else None,
        "root_source": root_source,
        "plugins": plugins,
        "models": models,
        "summary": {
            "plugins": len(plugins),
            "enabled_plugins": sum(plugin["enabled"] for plugin in plugins),
            "base_models": len(models["base_models"]),
            "loras": len(models["loras"]),
        },
        "warnings": warnings,
    }


def save_snapshot(
    report: dict[str, Any], directory: Path = SNAPSHOT_DIRECTORY
) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    json_path = directory / SNAPSHOT_JSON.name
    markdown_path = directory / SNAPSHOT_MARKDOWN.name
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    json_path.write_text(serialized + "\n", encoding="utf-8")
    markdown_path.write_text(format_markdown(report) + "\n", encoding="utf-8")
    return json_path, markdown_path


def load_snapshot(path: Path = SNAPSHOT_JSON) -> dict[str, Any]:
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ComfyUIInfoError(f"无法读取环境快照 {path}: {error}") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ComfyUIInfoError(f"环境快照格式无效 {path}: {error}") from error

    required = {
        "generated_at",
        "comfyui_root",
        "plugins",
        "models",
        "summary",
        "warnings",
    }
    if (
        not isinstance(report, dict)
        or report.get("schema_version") != 2
        or not required.issubset(report)
        or not isinstance(report["comfyui_root"], str)
    ):
        raise ComfyUIInfoError(f"环境快照结构无效或版本不兼容: {path}")
    return report


def _format_size(size_bytes: int) -> str:
    size = float(size_bytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size_bytes} B"


def format_markdown(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        "# ComfyUI 本地环境快照",
        "",
        f"- 生成时间：{report['generated_at']}",
        f"- ComfyUI 目录：`{report['comfyui_root']}`",
        f"- 插件：{summary['plugins']}（启用 {summary['enabled_plugins']}）",
        f"- 底模：{summary['base_models']}",
        f"- LoRA：{summary['loras']}",
        "",
        "## 插件",
        "",
    ]
    if report["plugins"]:
        for plugin in report["plugins"]:
            state = "启用" if plugin["enabled"] else "禁用"
            version = f" v{plugin['version']}" if plugin["version"] else ""
            display_name = plugin["display_name"] or plugin["name"]
            lines.append(f"- [{state}] {display_name}{version}：`{plugin['path']}`")
    else:
        lines.append("未发现。")

    for title, key in (("底模", "base_models"), ("LoRA", "loras")):
        lines.extend(["", f"## {title}", ""])
        models = report["models"][key]
        if models:
            for model in models:
                lines.append(
                    f"- `{model['relative_path']}`"
                    f"（{_format_size(model['size_bytes'])}）"
                )
        else:
            lines.append("未发现。")
    if report["warnings"]:
        lines.extend(["", "## 警告", ""])
        lines.extend(f"- {warning}" for warning in report["warnings"])
    return "\n".join(lines)


def _cache_matches_root(report: dict[str, Any], root: str | Path) -> bool:
    requested_root = Path(root).expanduser().resolve()
    cached_root = Path(report["comfyui_root"]).resolve()
    return os.path.normcase(str(cached_root)) == os.path.normcase(str(requested_root))


def _matches_keyword(keyword: str | None, *values: str | None) -> bool:
    if not keyword:
        return True
    folded_keyword = keyword.casefold()
    return any(folded_keyword in (value or "").casefold() for value in values)


def _build_view(
    report: dict[str, Any], detail: str, state: str, keyword: str | None
) -> dict[str, Any]:
    if detail == "summary":
        return {
            "schema_version": report["schema_version"],
            "generated_at": report["generated_at"],
            "comfyui_root": report["comfyui_root"],
            "summary": report["summary"],
            "warnings": report["warnings"],
            "snapshot": str(SNAPSHOT_JSON) if report["comfyui_root"] else None,
            "snapshot_state": state,
        }
    if detail == "compact":
        return {
            "schema_version": report["schema_version"],
            "generated_at": report["generated_at"],
            "comfyui_root": report["comfyui_root"],
            "keyword": keyword,
            "plugins": [
                {
                    "name": plugin["name"],
                    "enabled": plugin["enabled"],
                    "version": plugin["version"],
                }
                for plugin in report["plugins"]
                if _matches_keyword(
                    keyword, plugin["name"], plugin["display_name"]
                )
            ],
            "models": {
                "base_models": [
                    model["relative_path"]
                    for model in report["models"]["base_models"]
                    if _matches_keyword(keyword, model["name"])
                ],
                "loras": [
                    model["relative_path"]
                    for model in report["models"]["loras"]
                    if _matches_keyword(keyword, model["name"])
                ],
            },
            "warnings": report["warnings"],
            "snapshot_state": state,
        }
    raise ValueError(f"不支持的输出视图: {detail}")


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
    for title, key in (("底模", "base_models"), ("LoRA", "loras")):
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


def query_comfyui_info(
    root: str | Path | None = None,
    cached: bool = False,
    detail: str = "summary",
    keyword: str | None = None,
) -> dict[str, Any]:
    cache_error = None
    state = "refreshed"
    keyword = keyword.strip() if keyword else None
    if keyword is not None and detail != "compact":
        raise ComfyUIInfoError("--keyword 只能与 --compact 一起使用")
    if cached:
        try:
            cached_report = load_snapshot()
            requested_root = root or os.environ.get("COMFYUI_ROOT")
            if requested_root and not _cache_matches_root(
                cached_report, requested_root
            ):
                raise ComfyUIInfoError("快照根目录与本次指定目录不一致")
        except ComfyUIInfoError as error:
            cache_error = error
        else:
            report = cached_report
            state = "reused"
    if state == "refreshed":
        report = collect_comfyui_info(root=root)
        if cache_error and report["comfyui_root"] is not None:
            report["warnings"].append(f"缓存未复用，已重新扫描: {cache_error}")
        if report["comfyui_root"] is not None:
            save_snapshot(report)
    if detail == "full":
        report_path = (
            str(SNAPSHOT_JSON.resolve())
            if report["comfyui_root"] is not None
            else None
        )
        message = (
            f"完整报告已生成并保存在 {report_path}"
            if report_path
            else "未找到 ComfyUI 目录，完整报告未生成"
        )
        return {
            "message": message,
            "path": report_path,
            "generated_at": report["generated_at"],
            "snapshot_state": state,
        }
    return _build_view(report, detail, state, keyword)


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
