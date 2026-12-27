from pathlib import Path

from ..comfyui_info import query_comfyui_info
from ..comfyui_info.paths import resolve_asset
from ..planner.assets import _family, _metadata
from ..parameters.lora import guidance, read_lora


def inspect_sdxl_compatibility(keyword: str = "", refresh: bool = False) -> dict:
    """Rank local SDXL compatibility evidence. LoRA rows include metadata and tested settings when known. No weight deserialization or downloads."""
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
            if group == "loras" and (info := read_lora(file, refresh=refresh)):
                rows[-1]["metadata"] = {k:v for k,v in info.items() if k not in {"header_sha256","size"}}
                if card := guidance(info):
                    rows[-1]["lora_guide"] = card
    return dict(models=rows, snapshot_state=env["snapshot_state"], warnings=env["warnings"])
