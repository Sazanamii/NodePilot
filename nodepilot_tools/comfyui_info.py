import argparse
import json
import os
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

MODEL_EXTENSIONS = {
    ".bin",
    ".ckpt",
    ".gguf",
    ".pt",
    ".pth",
    ".safetensors",
}
BASE_MODEL_DIRECTORIES = ("checkpoints", "diffusion_models", "unet")
DEFAULT_COMFYUI_URL = "http://127.0.0.1:8188"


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

    project_root = Path(__file__).resolve().parent.parent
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


def _validate_base_url(base_url: str) -> str:
    normalized = base_url.rstrip("/")
    parsed = urlsplit(normalized)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ComfyUIInfoError(f"无效的 ComfyUI 地址: {base_url}")
    if parsed.path or parsed.query or parsed.fragment:
        raise ComfyUIInfoError(
            f"ComfyUI 地址只能包含协议、主机和端口: {base_url}"
        )
    return normalized


def fetch_loaded_nodes(
    base_url: str = DEFAULT_COMFYUI_URL, timeout: float = 2.0
) -> tuple[str, list[dict[str, Any]]]:
    normalized_url = _validate_base_url(base_url)
    not_found_errors: list[str] = []

    for api_path in ("/api/object_info", "/object_info"):
        endpoint = normalized_url + api_path
        request = Request(
            endpoint,
            headers={
                "Accept": "application/json",
                "User-Agent": "NodePilot-Local-Info/0.1",
            },
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.load(response)
        except HTTPError as error:
            if error.code == 404:
                not_found_errors.append(f"{api_path}: HTTP 404")
                continue
            raise ComfyUIInfoError(
                f"读取节点失败 {endpoint}: HTTP {error.code} {error.reason}"
            ) from error
        except (URLError, TimeoutError, OSError) as error:
            reason = getattr(error, "reason", error)
            raise ComfyUIInfoError(
                f"无法连接 ComfyUI {normalized_url}: {reason}"
            ) from error
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ComfyUIInfoError(
                f"ComfyUI 返回了无效节点数据 {endpoint}: {error}"
            ) from error

        if not isinstance(payload, dict):
            raise ComfyUIInfoError(f"节点数据格式错误 {endpoint}: 顶层不是对象")

        nodes = [
            {
                "name": class_name,
                "display_name": definition.get("display_name")
                or definition.get("name")
                or class_name,
                "category": definition.get("category") or "未分类",
                "description": definition.get("description") or "",
                "python_module": definition.get("python_module"),
            }
            for class_name, definition in payload.items()
            if isinstance(definition, dict)
        ]
        nodes.sort(
            key=lambda node: (
                node["category"].casefold(),
                node["display_name"].casefold(),
                node["name"].casefold(),
            )
        )
        return endpoint, nodes

    detail = ", ".join(not_found_errors)
    raise ComfyUIInfoError(f"ComfyUI 节点接口不存在: {detail}")


def collect_comfyui_info(
    root: str | Path | None = None,
    base_url: str = DEFAULT_COMFYUI_URL,
    timeout: float = 2.0,
    offline: bool = False,
) -> dict[str, Any]:
    if timeout <= 0:
        raise ComfyUIInfoError("timeout 必须大于 0")

    comfyui_root, root_source = find_comfyui_root(root)
    warnings: list[str] = []

    if comfyui_root is None:
        plugins: list[dict[str, Any]] = []
        models: dict[str, list[dict[str, Any]]] = {
            "base_models": [],
            "loras": [],
        }
        warnings.append(
            "未找到 ComfyUI 目录；请使用 --root 或设置 COMFYUI_ROOT"
        )
    else:
        if not _is_comfyui_root(comfyui_root):
            warnings.append(f"目录中缺少 main.py，可能不是 ComfyUI 根目录: {comfyui_root}")
        plugins = scan_plugins(comfyui_root, warnings)
        models = scan_models(comfyui_root, warnings)

    server: dict[str, Any] = {
        "base_url": None if offline else _validate_base_url(base_url),
        "reachable": False,
        "object_info_endpoint": None,
        "error": None,
    }
    nodes: dict[str, Any] = {
        "available": False,
        "source": "comfyui_api",
        "total": None,
        "items": [],
    }

    if offline:
        server["error"] = "已启用离线模式，未查询运行中的 ComfyUI"
        warnings.append("离线模式无法获取真实已加载节点")
    else:
        try:
            endpoint, node_items = fetch_loaded_nodes(base_url, timeout)
        except ComfyUIInfoError as error:
            server["error"] = str(error)
            warnings.append(f"{error}；启动 ComfyUI 后可获取节点清单")
        else:
            server["reachable"] = True
            server["object_info_endpoint"] = endpoint
            nodes.update(
                {
                    "available": True,
                    "total": len(node_items),
                    "items": node_items,
                }
            )

    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "comfyui_root": str(comfyui_root) if comfyui_root else None,
        "root_source": root_source,
        "server": server,
        "plugins": plugins,
        "models": models,
        "nodes": nodes,
        "summary": {
            "plugins": len(plugins),
            "enabled_plugins": sum(plugin["enabled"] for plugin in plugins),
            "base_models": len(models["base_models"]),
            "loras": len(models["loras"]),
            "loaded_nodes": nodes["total"],
        },
        "warnings": warnings,
    }


def _format_size(size_bytes: int) -> str:
    size = float(size_bytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size_bytes} B"


def format_text(report: dict[str, Any]) -> str:
    lines = [f"ComfyUI 目录: {report['comfyui_root'] or '未找到'}"]
    summary = report["summary"]
    lines.append(
        "汇总: "
        f"插件 {summary['plugins']}（启用 {summary['enabled_plugins']}），"
        f"底模 {summary['base_models']}，LoRA {summary['loras']}，"
        f"已加载节点 {summary['loaded_nodes'] if summary['loaded_nodes'] is not None else '未知'}"
    )

    lines.append(f"\n插件 ({len(report['plugins'])}):")
    if report["plugins"]:
        for plugin in report["plugins"]:
            state = "启用" if plugin["enabled"] else "禁用"
            version = f" v{plugin['version']}" if plugin["version"] else ""
            display_name = plugin["display_name"] or plugin["name"]
            lines.append(f"  [{state}] {display_name}{version}")
            lines.append(f"    {plugin['path']}")
    else:
        lines.append("  未发现")

    for title, key in (("底模", "base_models"), ("LoRA", "loras")):
        models = report["models"][key]
        lines.append(f"\n{title} ({len(models)}):")
        if models:
            for model in models:
                lines.append(
                    f"  [{model['category']}] {model['relative_path']} "
                    f"({_format_size(model['size_bytes'])})"
                )
        else:
            lines.append("  未发现")

    lines.append("\n已加载节点:")
    if report["nodes"]["available"]:
        lines.append(
            f"来源: {report['server']['object_info_endpoint']}，"
            f"共 {report['nodes']['total']} 个"
        )
        for node in report["nodes"]["items"]:
            display = node["display_name"]
            class_name = node["name"]
            name = display if display == class_name else f"{display} [{class_name}]"
            lines.append(f"  {node['category']} / {name}")
    else:
        lines.append("  未获取（不代表 ComfyUI 中没有节点）")

    if report["warnings"]:
        lines.append("\n警告:")
        lines.extend(f"  - {warning}" for warning in report["warnings"])

    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="读取本地 ComfyUI 的插件、底模、LoRA 和已加载节点"
    )
    parser.add_argument(
        "--root",
        help="ComfyUI 根目录；也可通过 COMFYUI_ROOT 环境变量设置",
    )
    parser.add_argument(
        "--url",
        default=os.environ.get("COMFYUI_URL", DEFAULT_COMFYUI_URL),
        help=f"ComfyUI 服务地址，默认 {DEFAULT_COMFYUI_URL}",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=2.0,
        help="节点 API 请求超时秒数，默认 2",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="只扫描文件，不连接 ComfyUI API",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="输出完整 JSON，便于其他程序处理",
    )
    parser.add_argument(
        "--output",
        help="同时将完整 JSON 写入指定文件",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        report = collect_comfyui_info(
            root=args.root,
            base_url=args.url,
            timeout=args.timeout,
            offline=args.offline,
        )
        serialized = json.dumps(report, ensure_ascii=False, indent=2)
        if args.output:
            output_path = Path(args.output).expanduser()
            output_path.write_text(serialized + "\n", encoding="utf-8")
    except (ComfyUIInfoError, OSError) as error:
        print(f"错误: {error}", file=sys.stderr)
        return 2

    if args.json:
        print(serialized)
    else:
        print(format_text(report))

    if report["comfyui_root"] is None and not report["nodes"]["available"]:
        return 1
    return 0
