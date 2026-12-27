import os
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .paths import extra_paths
from .snapshot import ComfyUIInfoError


MODEL_EXTENSIONS = {
    ".bin",
    ".ckpt",
    ".gguf",
    ".pt",
    ".pth",
    ".safetensors",
}
EXTRA_MODELS = ("controlnet", "upscale_models", "vae", "embeddings")
BASE_MODEL_DIRECTORIES = ("checkpoints", "diffusion_models", "unet")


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
    models_root: Path, category: str, warnings: list[str], folder=None
) -> list[dict[str, Any]]:
    directory = folder or models_root / category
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
                    "relative_path": category + "/" + file_path.relative_to(directory).as_posix(),
                    "path": str(file_path),
                    "size_bytes": size_bytes,
                }
            )
    return models


def scan_models(root: Path, warnings: list[str]) -> dict[str, list[dict[str, Any]]]:
    models_root = root / "models"
    if not models_root.is_dir():
        warnings.append(f"模型目录不存在: {models_root}")


    extra = extra_paths(root, warnings)

    def scan(category):
        rows = []
        seen = set()
        for folder in [models_root / category, *extra.get(category, [])]:
            if folder.resolve() in seen:
                continue
            seen.add(folder.resolve())
            rows.extend(_scan_model_directory(models_root, category, warnings, folder))
        return rows

    base_models: list[dict[str, Any]] = []
    for category in BASE_MODEL_DIRECTORIES:
        base_models.extend(scan(category))
    loras = scan("loras")
    base_models.sort(key=lambda model: model["relative_path"].casefold())
    loras.sort(key=lambda model: model["relative_path"].casefold())
    return {"base_models": base_models, "loras": loras,
            **{k: scan(k) for k in EXTRA_MODELS}}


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
            **{k: [] for k in EXTRA_MODELS},
        }
        warnings.append("未找到 ComfyUI 目录；请使用 --root 或设置 COMFYUI_ROOT")
    else:
        if not _is_comfyui_root(comfyui_root):
            warnings.append(f"目录中缺少 main.py，可能不是 ComfyUI 根目录: {comfyui_root}")
        plugins = scan_plugins(comfyui_root, warnings)
        models = scan_models(comfyui_root, warnings)

    mapped = extra_paths(comfyui_root, []) if comfyui_root else {}
    return {
        "schema_version": 4,
        "model_status": {
            k: "available" if models[k] else "empty" if comfyui_root and
            ((comfyui_root / "models" / k).is_dir() or any(p.is_dir() for p in mapped.get(k, []))) else "missing" for k in EXTRA_MODELS
        },
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "comfyui_root": str(comfyui_root) if comfyui_root else None,
        "root_source": root_source,
        "plugins": plugins,
        "models": models,
        "summary": {
            "plugins": len(plugins),
            "enabled_plugins": sum(plugin["enabled"] for plugin in plugins),
            "base_models": len(models["base_models"]),
            **{k: len(models[k]) for k in ("loras", *EXTRA_MODELS)},
        },
        "warnings": warnings,
    }
