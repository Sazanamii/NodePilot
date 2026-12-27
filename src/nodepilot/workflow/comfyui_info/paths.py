"""Read local ComfyUI model roots without importing ComfyUI."""
import os
from pathlib import Path
import yaml


def extra_paths(root, warnings):
    path = Path(root) / "extra_model_paths.yaml"
    if not path.is_file():
        return {}
    try:
        config = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
        if not isinstance(config, dict):
            raise ValueError("Expected a mapping")
        result = {}
        for section in config.values():
            if not isinstance(section, dict):
                continue
            base = path.parent / os.path.expandvars(os.path.expanduser(str(section.get("base_path",""))))
            for key, value in section.items():
                if key in ("base_path","is_default") or not isinstance(value,str):
                    continue
                for line in value.splitlines():
                    if line.strip():
                        folder = (base / line.strip()).resolve()
                        result.setdefault(key, []).append(folder)
        return result
    except (OSError, ValueError, yaml.YAMLError) as exc:
        warnings.append(f"extra_model_paths.yaml: {exc}")
        return {}


def resolve_asset(root, category, name):
    roots = [root / "input"] if category == "input" else [
        root / "models" / category, *extra_paths(root, []).get(category, [])]
    matches = set()
    for base in roots:
        path = (base / name).resolve()
        if path.is_relative_to(base.resolve()) and path.is_file():
            matches.add(path)
    return next(iter(matches)) if len(matches) == 1 else None
