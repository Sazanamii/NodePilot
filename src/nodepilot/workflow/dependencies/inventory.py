"""Portable inventory for one UI workflow. Never import plugin code or deserialize weights."""

import hashlib
import re
from pathlib import Path, PureWindowsPath

from ..comfyui_info import ComfyUIInfoError, query_comfyui_info
from ..errors import WorkflowError
from ..workflow_editor.document import _is_link
from ..workflow_editor.registry import asset_choices

LOADERS = {
    "CheckpointLoaderSimple": {"ckpt_name": "checkpoints"},
    "CheckpointLoader": {"ckpt_name": "checkpoints"},
    "LoraLoader": {"lora_name": "loras"},
    "LoraLoaderModelOnly": {"lora_name": "loras"},
    "ControlNetLoader": {"control_net_name": "controlnet"},
    "DiffControlNetLoader": {"control_net_name": "controlnet"},
    "VAELoader": {"vae_name": "vae"},
    "UNETLoader": {"unet_name": "diffusion_models"},
    "CLIPLoader": {"clip_name": "text_encoders"},
    "DualCLIPLoader": {"clip_name1": "text_encoders", "clip_name2": "text_encoders"},
    "UpscaleModelLoader": {"model_name": "upscale_models"},
    "LoadImage": {"image": "input"},
}


def _version(root):
    if root:
        try:
            text = (root / "comfyui_version.py").read_text(encoding="utf8")
        except (OSError, UnicodeError):
            return None
        match = re.search(r"""^__version__\s*=\s*['"]([^'"]+)['"]""", text, re.M)
        return match[1] if match else None


def _file(root, category, name, digest):
    if not root:
        return {}
    base = root / "input" if category == "input" else root / "models" / category
    try:
        path = (base / name).resolve()
        if not path.is_relative_to(base.resolve()) or not path.is_file():
            return {}
        with path.open("rb") as stream:
            before = path.stat()
            info = dict(size=before.st_size)
            if digest:
                info["sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
                after = path.stat()
                if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
                    raise WorkflowError("文件在校验期间被修改，请重试")
            return info
    except OSError:
        return {}


def _signature(schema):
    inputs = schema.get("input", {})
    ports = {}
    for group in ("required", "optional"):
        for field, spec in inputs.get(group, {}).items():
            if spec:
                kind = "COMBO" if isinstance(spec[0], list) else spec[0]
                ports[field] = [group, kind]
    return dict(inputs=ports, outputs=schema.get("output", []), output_node=schema.get("output_node"))


def inventory(doc, registry, root, external, digest, refresh):
    env = {}
    if root or not external:
        try:
            if refresh and not root:
                # A configured installation may be outside the scanner's default locations.
                previous = query_comfyui_info(cached=True, detail="compact")
                if previous.get("snapshot_state") == "refreshed":
                    env = previous
                else:
                    root = previous.get("comfyui_root")
            if not env:
                env = query_comfyui_info(root=root, cached=not refresh, detail="compact")
        except ComfyUIInfoError as exc:
            raise WorkflowError(str(exc)) from exc
    folder = Path(env["comfyui_root"]) if env.get("comfyui_root") else None
    plugins = {p["name"]: p for p in env.get("plugins", [])}
    nodes, assets, files = {}, {}, {}
    for key, node in doc.data.items():
        kind = node["class_type"]
        schema = registry.nodes.get(kind)
        module = (schema or {}).get("python_module") or ""
        plugin = module.removeprefix("custom_nodes.") if module.startswith("custom_nodes.") else None
        installed = (plugins.get(plugin) or plugins.get(f"{plugin}.py")) if plugin else None
        nodes[kind] = dict(available=schema is not None, module=module, plugin=plugin,
                           version=installed.get("version") if installed else None,
                           enabled=installed.get("enabled") if installed else None,
                           ports=_signature(schema) if schema else None)
        for field, category in LOADERS.get(kind, {}).items():
            value = node["inputs"].get(field)
            entry = dict(node_id=key, field=field, category=category)
            assets[f"{key}.{field}"] = entry
            if _is_link(value):
                entry.update(state="dynamic")
                continue
            if (not isinstance(value, str) or not value.strip() or PureWindowsPath(value).anchor
                    or ".." in PureWindowsPath(value).parts or ":" in value or "\0" in value):
                entry.update(state="invalid")
                continue
            name = value.replace("\\", "/")
            options = asset_choices(schema or {}, field)
            listed = options is not None and any(opt.replace("\\", "/") == name for opt in options)
            entry.update(name=name)
            if not listed:
                entry.update(state="unlisted" if options is not None else "unknown")
                continue
            if (category, name) not in files:
                files[category, name] = _file(folder, category, name, digest)
            info = files[category, name]
            entry.update(info, state="local" if info else "listed")
    manifest = dict(format="nodepilot-dependencies-v1", revision=doc.revision,
                    comfyui_version=_version(folder), hash_files=digest, nodes=nodes, assets=assets)
    return manifest, dict(snapshot_state=env.get("snapshot_state", "external_schema"),
                          generated_at=env.get("generated_at"), schema_source=registry.source)
