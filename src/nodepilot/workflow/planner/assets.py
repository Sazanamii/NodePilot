"""Rank only assets exposed by the installed loader nodes."""

import json
import re
from pathlib import Path, PureWindowsPath

from ..comfyui_info import query_comfyui_info
from ..workflow_editor.registry import NodeRegistry

LOADERS = {
    "checkpoint": ("CheckpointLoaderSimple", "ckpt_name"),
    "lora": ("LoraLoader", "lora_name"),
    "pose_model": ("ControlNetLoader", "control_net_name"),
    "pose_image": ("LoadImage", "image"),
}


def _names(registry, role):
    kind, field = LOADERS[role]
    spec = registry.nodes.get(kind, {}).get("input", {}).get("required", {}).get(field)
    if not spec:
        return []
    names = spec[0]
    if names == "COMBO" and len(spec) > 1:
        names = spec[1].get("options", [])
    if not isinstance(names, list):
        return []
    return sorted({n for n in names if isinstance(n, str) and n.strip()
                   and not PureWindowsPath(n).anchor and ".." not in PureWindowsPath(n).parts})


def _metadata(path):
    if path.suffix.lower() != ".safetensors":
        return ""
    try:
        with path.open("rb") as file:
            length = int.from_bytes(file.read(8), "little")
            if not 0 < length <= 8_000_000:
                return ""
            meta = json.loads(file.read(length)).get("__metadata__", {})
        return " ".join(str(meta.get(k, "")) for k in
                        ("ss_base_model_version", "modelspec.architecture")).strip()
    except (OSError, ValueError, AttributeError, RecursionError):
        return ""


def _family(text):
    text = text.casefold()
    if re.search(r"flux|sd[ _.-]?v?(?:15|21|[123])(?!\d)|stable.diffusion.v[12]|refiner", text):
        return "conflict"
    if re.search(r"sd[ _.-]?xl|stable.diffusion.xl|animagine[ _.-]?xl|open[ _-]?pose[ _.-]?xl", text):
        return "sdxl"
    return "unknown"


def _score(name, hint):
    stem = PureWindowsPath(name).stem.casefold()
    hint = hint.strip().casefold()
    if not hint or not stem:
        return 0
    if hint in (stem, name.casefold(), PureWindowsPath(name).name.casefold()):
        return 3
    return int(hint in stem)


def match_assets(assets, hints, object_info_path):
    registry = NodeRegistry.load(object_info_path, False)
    # A supplied schema can belong to a different ComfyUI installation.
    inventory = (query_comfyui_info(cached=True, detail="compact") if object_info_path is None
                 else dict(comfyui_root=None, snapshot_state="external_schema", generated_at=None))
    root = inventory["comfyui_root"]
    local = {}
    if root:
        for role, group, folder in (("checkpoint", "base_models", "checkpoints"), ("lora", "loras", "loras")):
            base = (Path(root) / "models" / folder).resolve()
            for relative in inventory["models"][group]:
                if relative.startswith(folder + "/"):
                    path = (Path(root) / "models" / relative).resolve()
                    if path.is_relative_to(base):
                        local[role, relative.split("/", 1)[1]] = path
    report = {}
    for role, explicit in assets.items():
        if explicit:
            continue
        hint = hints.get(role, "")
        ranked = []
        for name in _names(registry, role):
            path = local.get((role, name.replace("\\", "/")))
            if path and not path.is_file():
                continue
            if role == "pose_model" and not re.search("open[ _-]?pose", name, re.I):
                continue
            score = _score(name, hint)
            if hint.strip() and not score:
                continue
            if role == "pose_image":
                evidence = "image"
            else:
                # Read small headers only, never deserialize checkpoints or tensors.
                family = _family(_metadata(path)) if path and role == "lora" else "unknown"
                evidence = "metadata" if family == "sdxl" else "filename"
                if family == "unknown":
                    family = _family(name)
                if family == "conflict":
                    continue
                if family == "unknown":
                    evidence = "unknown"
            ranked.append(dict(name=name, evidence=evidence, score=score))
        ranked.sort(key=lambda item: -item["score"])
        selected = None
        if ranked:
            best = ranked[0]
            unique = len(ranked) == 1 or best["score"] > ranked[1]["score"]
            if (unique and best["evidence"] != "unknown"
                    and (role != "pose_image" or best["score"] == 3)):
                selected = best["name"]
        report[role] = dict(selected=selected, candidates=ranked[:8], count=len(ranked))
    return dict(matches=report, snapshot_state=inventory["snapshot_state"],
                generated_at=inventory["generated_at"], schema_source=registry.source)
