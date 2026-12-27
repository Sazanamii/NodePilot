"""Compile an agent-authored graph to standard UI editor operations."""

from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..errors import WorkflowError
from ..parameters import load_presets, resolve_sampling
from ..parameters.linework import review_linework
from ..parameters.lora import local_guide
from ..workflow_editor.document import WorkflowDocument, _is_link
from ..workflow_editor.health import graph_health
from ..workflow_editor.patch import prepare_patch
from ..workflow_editor.registry import NodeRegistry
from ..workflow_editor.validation import validate_document
from .assets import match_assets


class NodeSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    class_type: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    title: str | None = None


class GraphDesign(BaseModel):
    """Use [alias,slot] links. 'base' is the checkpoint loader. Outputs use slot 0."""

    model_config = ConfigDict(extra="forbid", strict=True)
    nodes: dict[str, NodeSpec] = Field(min_length=1)
    outputs: list[str] = Field(default_factory=list)
    seed: int | None = Field(default=None, ge=0, lt=2**53)


def _order(nodes):
    sorter = TopologicalSorter()
    for name, node in nodes.items():
        if not name or name == "base":
            raise WorkflowError("Use nonempty aliases. base is reserved for the checkpoint.")
        sorter.add(name)
        for field, link in node.inputs.items():
            if not _is_link(link) or link[0] == "base":
                continue
            if link[0] not in nodes:
                raise WorkflowError(f"{name}.{field}: unknown source {link[0]}")
            sorter.add(name, link[0])
    try:
        return list(sorter.static_order())
    except CycleError as exc:
        raise WorkflowError(f"Cycle in graph: {exc.args[1]}") from exc


def plan_graph(design, checkpoint, object_info_path=None, auto_match=False):
    if not checkpoint and auto_match:
        report = match_assets({"checkpoint": None}, {}, object_info_path)
        checkpoint = report["matches"]["checkpoint"]["selected"]
        if not checkpoint:
            return dict(status="needs_input", missing_assets=["checkpoint"], asset_report=report)
    if not checkpoint:
        return dict(status="needs_input", missing_assets=["checkpoint"])
    registry = NodeRegistry.load(object_info_path, False)
    config = load_presets()
    ops, ids, guidance = [], {}, {}
    checkpoints = {"base": checkpoint}
    nodes = design.nodes
    order = _order(nodes)
    missing = sorted({n.class_type for n in nodes.values()} - registry.nodes.keys())
    if missing:
        return dict(status="blocked", missing_nodes=missing)

    def add(kind, title, inputs):
        key = str(len(ops) + 1)
        ops.append(dict(op="add_node", node_id=key, title=title, class_type=kind, inputs=inputs))
        return [key, 0]

    ids["base"] = add("CheckpointLoaderSimple", "底模", {"ckpt_name": checkpoint})[0]
    for name in order:
        spec = nodes[name]
        kind = spec.class_type
        args = {k: [ids[v[0]], v[1]] if _is_link(v) else v for k, v in spec.inputs.items()}
        model = spec.inputs.get("model", ["base", 0])
        source = checkpoints.get(model[0]) if _is_link(model) else None
        if kind == "CheckpointLoaderSimple":
            name_input = spec.inputs.get("ckpt_name")
            if isinstance(name_input, str):
                checkpoints[name] = name_input
        elif "model" in spec.inputs or kind == "LoraLoader":
            checkpoints[name] = source
        if kind == "KSampler":
            args.setdefault("model", ["1", 0])
            latent = spec.inputs.get("latent_image")
            parent = nodes.get(latent[0]) if _is_link(latent) else None
            native = parent and parent.class_type == "KSampler"
            scaled = parent and parent.class_type in ("LatentUpscaleBy", "LatentUpscale")
            # Encoded or transformed latents should not silently get full denoise.
            second = bool(parent and parent.class_type not in ("EmptyLatentImage", "EmptySD3LatentImage"))
            profile = "native_refine" if native else "refine"
            if scaled and parent.inputs.get("upscale_method") == "nearest-exact":
                profile = "upscale_lines"
            plan = resolve_sampling(config, checkpoint=source, two_pass=second,
                                    refinement_profile=profile)["refine" if second else "sampler"]
            defaults = {k: v for k, v in plan["values"].items() if k not in args}
            args.update(defaults)
            guidance[name] = dict(preset=plan["preset"], filled=defaults)
            if design.seed is not None:
                args.setdefault("seed", design.seed)
        elif kind == "LoraLoader":
            args.setdefault("model", ["1", 0])
            args.setdefault("clip", ["1", 1])
            filename = args.get("lora_name")
            card = local_guide(filename, source) if isinstance(filename, str) else None
            if card:
                guidance[name] = card
                for field in ("strength_model", "strength_clip"):
                    args.setdefault(field, card[field])
        elif kind == "CLIPTextEncode":
            args.setdefault("clip", ["1", 1])
        elif kind in ("VAEDecode", "VAEDecodeTiled", "VAEEncode", "VAEEncodeTiled"):
            args.setdefault("vae", ["1", 2])
        elif kind == "EmptyLatentImage":
            args.setdefault("batch_size", 1)
        ids[name] = add(kind, spec.title or name, args)[0]

    if len(set(design.outputs)) != len(design.outputs):
        raise WorkflowError("Duplicate output alias")
    for index, name in enumerate(design.outputs, 1):
        if name not in nodes:
            raise WorkflowError(f"Unknown output alias {name}")
        types = registry.nodes[nodes[name].class_type].get("output", [])
        image = [ids[name], 0]
        if types and types[0] == "LATENT":
            image = add("VAEDecode", f"{name} · 解码", dict(samples=image, vae=["1", 2]))
        elif not types or types[0] != "IMAGE":
            raise WorkflowError(f"{name}: expected LATENT or IMAGE at slot 0")
        add("SaveImage", f"{name} · 保存", dict(images=image, filename_prefix=f"NodePilot/stage{index}"))

    doc, _, errors = prepare_patch(WorkflowDocument(Path("preview.json"), {}), ops, registry, True)
    if not errors:
        errors = [e for e in validate_document(doc, registry) if e["code"] != "pending_seed"]
    if errors:
        return dict(status="blocked", errors=errors, roles=ids)
    health = graph_health(doc, registry)
    if not health["output_nodes"]:
        health["output_nodes"] = [op["node_id"] for op in ops
                                  if op["class_type"] in ("SaveImage", "PreviewImage")]
    if health["blockers"] or not health["output_nodes"]:
        return dict(status="blocked", reason="Check graph outputs", **health)
    return dict(status="ready", tool="apply_comfyui_workflow_patch", roles=ids,
                guidance=guidance, linework_advice=review_linework(doc.data),
                pending_seeds=doc.pending(), **health,
                arguments=dict(create=True, auto_layout=True, draft=bool(doc.pending()),
                               object_info_path=object_info_path, operations=ops))
