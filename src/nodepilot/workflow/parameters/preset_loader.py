"""读取项目预设，安装包内的默认配置用于无项目目录的场景。"""

import sys
from pathlib import Path

import yaml

from ..errors import WorkflowError


def load_presets(path: str | None = None) -> dict:
    if path is not None:
        source = Path(path).expanduser()
    else:
        package_root = Path(__file__).resolve().parents[3]
        candidates = [Path("presets.yaml")]
        if package_root.name == "src":
            candidates.append(package_root.parent / "presets.yaml")
        candidates.extend([
            package_root / "share/nodepilot/presets.yaml",
            Path(sys.prefix) / "share/nodepilot/presets.yaml",
        ])
        source = next((p for p in candidates if p.is_file()), candidates[0])
    try:
        config = yaml.safe_load(source.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise WorkflowError(f"无法读取参数预设 {source}: {exc}") from exc
    if not isinstance(config, dict) or config.get("version") != 1:
        raise WorkflowError(f"仅支持 version: 1 的参数预设文件 {source}")
    return config
