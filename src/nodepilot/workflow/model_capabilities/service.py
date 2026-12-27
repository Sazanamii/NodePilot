from pathlib import Path

from ..comfyui_info import query_comfyui_info
from ..comfyui_info.paths import resolve_asset
from ..planner.assets import _family, _metadata


def inspect_sdxl_compatibility(keyword: str = "", refresh: bool = False) -> dict:
    """Rank local SDXL compatibility evidence. No weight deserialization or downloads."""
    env = query_comfyui_info(cached=not refresh, detail="compact", keyword=keyword)
    rows = []
    for group in ("base_models","loras","controlnet"):
        for relative in env["models"][group]:
            folder, name = relative.split("/",1)
            file = resolve_asset(Path(env["comfyui_root"]), folder, name)
            evidence, family = "unknown", "unknown"
            if file:
                family = _family(_metadata(file))
                evidence = "metadata"
                if family == "unknown":
                    family = _family(name)
                    evidence = "filename" if family != "unknown" else "unknown"
            rows.append(dict(name=name, category=folder, evidence=evidence, sdxl=family,
                             status="resolved" if file else "missing_or_ambiguous"))
    return dict(models=rows, snapshot_state=env["snapshot_state"], warnings=env["warnings"])
