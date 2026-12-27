"""LoRA header inspection and short, locally calibrated instructions."""

import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path, PureWindowsPath

from ..comfyui_info.paths import resolve_asset
from ..comfyui_info.scan import find_comfyui_root
from ..comfyui_info.snapshot import ComfyUIInfoError


def _number(value):
    try:
        number = float(value)
        if math.isfinite(number):
            return int(number) if number.is_integer() else number
    except (TypeError, ValueError, OverflowError):
        pass
    return None


@lru_cache(maxsize=128)
def _header(path, size, mtime_ns, inode):
    with path.open("rb") as stream:
        length = int.from_bytes(stream.read(8), "little")
        if not 0 < length <= min(size - 8, 8_000_000):
            return None
        raw = stream.read(length)
    header = json.loads(raw)
    if not isinstance(header, dict):
        return None
    meta = header.pop("__metadata__", {})
    if not isinstance(meta, dict):
        return None

    def label(key):
        value = meta.get(key)
        return value[:180] if isinstance(value, str) else ""

    parts = [
        part
        for part in ("unet", "te1", "te2", "te")
        if any(key.startswith(f"lora_{part}_") for key in header)
    ]
    return dict(
        family=label("ss_base_model_version"),
        architecture=label("modelspec.architecture"),
        trained_on=PureWindowsPath(label("ss_sd_model_name")).name,
        dim=_number(meta.get("ss_network_dim")),
        alpha=_number(meta.get("ss_network_alpha")),
        steps=_number(meta.get("ss_steps")),
        epoch=_number(meta.get("ss_epoch")),
        resolution=label("modelspec.resolution") or label("ss_resolution"),
        module=label("ss_network_module"),
        components=tuple(parts),
        header_sha256=hashlib.sha256(raw).hexdigest(),
        size=size,
    )


def read_lora(path, *, refresh=False):
    if not path or path.suffix.lower() != ".safetensors":
        return None
    try:
        stat = path.stat()
        if refresh:
            _header.cache_clear()
        result = _header(path, stat.st_size, stat.st_mtime_ns, stat.st_ino)
        return dict(result) if result else None
    except (ValueError, OSError, RecursionError, OverflowError):
        return None


@lru_cache(maxsize=1)
def catalog():
    return json.loads(Path(__file__).with_name("lora_profiles.json").read_text(encoding="utf8"))


def guidance(info, checkpoint=None):
    """Never put arbitrary Safetensors metadata in a model instruction."""
    if not info:
        return None
    profiles = catalog()
    entry = profiles["headers"].get(info["header_sha256"])
    if not entry or entry["size"] != info["size"]:
        return None
    base = profiles["checkpoint"]
    if checkpoint and PureWindowsPath(checkpoint).name.casefold() != base.casefold():
        return None
    card = profiles["weights"].get(entry["weight"])
    if not card:
        return None
    return dict(
        checkpoint=base,
        training={key: info.get(key) for key in ("dim", "alpha", "steps", "epoch", "components")},
        strength_model=card["model"],
        strength_clip=card["clip"],
        trigger_candidate=card["trigger"],
        note=card["note"],
        tested=list(card["tested"]),
        evidence="single_seed_comparison",
    )


def local_guide(name, checkpoint):
    if (
        not name
        or not checkpoint
        or PureWindowsPath(name).anchor
        or ".." in PureWindowsPath(name).parts
    ):
        return None
    try:
        root, _ = find_comfyui_root()
        if root:
            return guidance(read_lora(resolve_asset(root, "loras", name)), checkpoint)
    except (ComfyUIInfoError, OSError, ValueError):
        return None
    return None


def strengths(guide, model, clip, *, default, coupled=True):
    """Preserve explicit zeros and the compose tool's legacy single-strength form."""
    if clip is None:
        if coupled and model is not None:
            clip = model
        else:
            clip = guide["strength_clip"] if guide else default
    if model is None:
        model = guide["strength_model"] if guide else default
    return model, clip


def with_lora_settings(result, *, refresh=False):
    profiles = catalog()
    known = {row["file"].casefold() for row in profiles["headers"].values()}
    settings = {}
    for relative in result.get("models", {}).get("loras", []):
        if not result.get("comfyui_root") or Path(relative).name.casefold() not in known:
            continue
        name = relative.removeprefix("loras/")
        info = read_lora(
            resolve_asset(Path(result["comfyui_root"]), "loras", name), refresh=refresh
        )
        if card := guidance(info):
            settings[name] = {
                k: card[k] for k in ("strength_model", "strength_clip", "trigger_candidate")
            }
    if settings:
        return dict(result, lora_settings={"checkpoint": profiles["checkpoint"], "files": settings})
    return result
