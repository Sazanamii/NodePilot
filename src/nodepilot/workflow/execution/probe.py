from typing import Any
from uuid import uuid4

from ...runtime.execution.guard import before_submit
from ..errors import WorkflowError
from ..workflow_editor import NodeRegistry, WorkflowDocument
from ..workflow_editor.document import _is_link
from ..workflow_editor.health import graph_health
from ..workflow_editor.patch import prepare_patch
from .jobs import enqueue_document


def probe_comfyui_workflow(workflow_path: str, node_ids: list[str], seed: int = 42,
                           save_latent: bool = False, execute: bool = False,
                           vae_id: str | None = None, slots: dict[str, int] | None = None,
                           base_hash: str | None = None, object_info_path: str | None = None) -> dict[str, Any]:
    """分阶段排查模糊和伪影，查看中间节点。Preview selected LATENT or IMAGE outputs on a pruned in-memory canvas.
    execute=true queues one trusted graph. Use get_comfyui_job with prompt_id,
    matching output IDs to stages. Set vae_id for ambiguous decoder sources.
    Forces literal sampler seeds and standard latent batch sizes. Never edits the source.
    """
    doc = WorkflowDocument.load(workflow_path)
    if base_hash is not None and doc.revision != base_hash:
        raise WorkflowError("Workflow changed")
    if not node_ids or len(set(node_ids)) != len(node_ids) or not 0 <= seed < 2**53:
        raise WorkflowError("Provide distinct node IDs and a safe nonnegative seed")
    registry = NodeRegistry.load(object_info_path, False)
    data = doc.data
    targets = {}
    for key in node_ids:
        if key not in data or not key.isdecimal():
            raise WorkflowError(f"Unknown node {key}")
        outputs = registry.get(data[key]["class_type"])["output"]
        slot = (slots or {}).get(key, 0)
        if not 0 <= slot < len(outputs) or outputs[slot] not in ("IMAGE", "LATENT"):
            raise WorkflowError(f"Expected IMAGE or LATENT at {key}:{slot}")
        targets[key] = (slot, outputs[slot])
    roots = list(targets)
    if any(kind == "LATENT" for _, kind in targets.values()):
        choices = {(str(v[0]), v[1]) for n in data.values()
                   if n["class_type"] in ("VAEDecode", "VAEDecodeTiled")
                   and _is_link(v := n["inputs"].get("vae"))}
        if vae_id or not choices:
            choices = {(k, i) for k, n in data.items() if vae_id is None or k == vae_id
                       for i, t in enumerate(registry.nodes.get(n["class_type"], {}).get("output", []))
                       if t == "VAE"}
        if len(choices) != 1:
            raise WorkflowError("Select one VAE source using vae_id")
        vae = list(choices.pop())
        roots.append(vae[0])
    keep = set()
    while roots:
        key = roots.pop()
        if key in keep:
            continue
        if key not in data:
            raise WorkflowError(f"Missing upstream node {key}")
        keep.add(key)
        node = data[key]
        if registry.nodes.get(node["class_type"], {}).get("output_node"):
            raise WorkflowError(f"Output node {key} would have side effects. Select its upstream node")
        roots.extend(str(v[0]) for v in node["inputs"].values() if _is_link(v))
    ops = [dict(op="remove_node", node_id=k) for k in data if k not in keep]
    for k in sorted(keep):
        node = data[k]
        values = {}
        for name, value in node["inputs"].items():
            if name in ("seed", "noise_seed", "batch_size"):
                if _is_link(value):
                    raise WorkflowError(f"Cannot override linked {k}.{name}")
                values[name] = 1 if name == "batch_size" else seed
        if values:
            ops.append(dict(op="set_parameters", node_id=k, values=values))
    next_id = max(map(int, data))
    def add(kind, **inputs):
        nonlocal next_id
        next_id += 1
        ops.append(dict(op="add_node", node_id=str(next_id), class_type=kind, inputs=inputs))
        return [str(next_id), 0]

    stages = {}
    folder = "NodePilot/probes/" + uuid4().hex
    for key, (slot, kind) in targets.items():
        prefix = f"{folder}/node_{key}"
        source = [key, slot]
        stage = stages[key] = dict(slot=slot, kind=kind, prefix=prefix)
        if kind == "LATENT":
            if save_latent:
                stage["latent_id"] = add("SaveLatent", samples=source, filename_prefix=prefix)[0]
            source = add("VAEDecode", samples=source, vae=vae)
        stage["image_id"] = add("SaveImage", images=source, filename_prefix=prefix)[0]
    candidate, _, errors = prepare_patch(doc, ops, registry)
    health = graph_health(candidate, registry)
    errors.extend(health["blockers"])
    view = dict(submitted=False, revision=doc.revision, stages=stages, seed=seed,
                errors=errors, status="blocked" if errors else "preview")
    if execute and not errors:
        before_submit("probe", nodes=len(targets))
        view.update(enqueue_document(candidate, health["warnings"]))
        view.update(status="queued" if view["submitted"] else "rejected", revision=doc.revision)
    return view
