import json
from pathlib import Path
from typing import Any


SNAPSHOT_DIRECTORY = Path(".nodepilot")
SNAPSHOT_JSON = SNAPSHOT_DIRECTORY / "comfyui-info.json"
SNAPSHOT_MARKDOWN = SNAPSHOT_DIRECTORY / "comfyui-info.md"


class ComfyUIInfoError(Exception):
    pass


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
        "model_status",
        "summary",
        "warnings",
    }
    if (
        not isinstance(report, dict)
        or report.get("schema_version") != 4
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

    for title, key in (("底模", "base_models"), ("LoRA", "loras")) + tuple((k, k) for k in report["model_status"]):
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
