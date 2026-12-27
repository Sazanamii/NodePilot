from typing import Any, Literal, get_args

from ...runtime.execution.guard import before_submit
from ..canvas_bridge.client import _command, _read, backup_canvas
from .tracking import start_batch, save
from ..errors import WorkflowError
from ..workflow_editor import NodeRegistry
from ..workflow_editor.canvas import CONTROL, update_widgets
from ..workflow_editor.health import graph_health
from ..workflow_editor.patch import prepare_patch

SeedMode = Literal["randomize", "increment", "decrement", "fixed"]


def batch_generate_comfyui(tab: str, base_hash: str, batch_count: int, batch_size: int = 1,
                           seed_mode: SeedMode = "randomize", execute: bool = False,
                           object_info_path: str | None = None,
                           execution_mode: Literal["canvas"] = "canvas") -> dict[str, Any]:
    """Preview native queue rounds on a visible tab from get_comfyui_canvas.
    Only execute=true changes the canvas and queues jobs. Sets the single empty latent
    batch size and all standard sampler seed controls. Counts indicate admission only.
    Never automatically retry a partial or unknown result. Check ComfyUI first.
    """
    if not tab or not base_hash or execution_mode != "canvas" or seed_mode not in get_args(SeedMode):
        raise WorkflowError("Expected a canvas tab, revision and supported seed mode")
    if any(type(n) is not int or not 1 <= n < 2**53 for n in (batch_count, batch_size)):
        raise WorkflowError("Batch count and size must be positive safe integers")
    source, doc = _read(tab)
    if doc.revision != base_hash:
        raise WorkflowError("Canvas changed. Read again before queueing")
    if not source.get("nativeBatch"):
        raise WorkflowError("Update nodepilot_bridge and reload ComfyUI")
    latents = [k for k, n in doc.data.items() if n["class_type"] in ("EmptyLatentImage", "EmptySD3LatentImage")]
    if len(latents) != 1 or type(doc.data[latents[0]]["inputs"].get("batch_size")) is not int:
        raise WorkflowError("Expected one empty latent with an unlinked batch_size")
    samplers = {"KSampler": "seed", "KSamplerAdvanced": "noise_seed"}
    targets = [k for k, n in doc.data.items() if n["class_type"] in samplers]
    if not targets:
        raise WorkflowError("Expected a KSampler or KSamplerAdvanced")
    registry = NodeRegistry.load(object_info_path, False)
    ops = [dict(op="set_parameters", node_id=latents[0], values={"batch_size": batch_size})]
    if doc.pending():
        ops.append(dict(op="set_seeds", seed="random" if execute else 0, scope="pending"))
    candidate, _, errors = prepare_patch(doc, ops, registry)
    health = graph_health(candidate, registry)
    errors.extend(health["blockers"])
    for warning in health["warnings"]:
        if warning["code"] == "unused_branch" and warning["node_id"] in [*latents, *targets]:
            errors.append(warning)
    view = dict(tab=tab, revision=base_hash, batch_count=batch_count, batch_size=batch_size,
                requested_images=batch_count * batch_size, seed_mode=seed_mode, sampler_ids=targets,
                latent_id=latents[0], errors=errors, warnings=health["warnings"],
                status="blocked" if errors else "preview", queued_rounds=0)
    if errors:
        return view
    nodes = candidate.nodes()
    for key in targets:
        node = candidate.data[key]
        if type(node["inputs"].get(samplers[node["class_type"]])) is not int:
            raise WorkflowError("Linked sampler seeds are unsupported")
        update_widgets(nodes[key], {CONTROL: seed_mode})
    if not execute:
        return view
    view.update(backup_canvas(doc), status="unknown", queued_rounds=None)
    batch = start_batch(batch_count, "canvas", revision=base_hash, batch_size=batch_size,
                        backup_id=view["backup_id"], sampler_ids=targets)
    view["batch_id"] = batch["batch_id"]
    try:
        before_submit("canvas", batch_id=batch["batch_id"])
        reply = _command(action="queue", tab=tab, token=source["token"], canvas=candidate.canvas,
                         count=batch_count, batch_id=batch["batch_id"])
    except WorkflowError as exc:
        return dict(view, reason=str(exc))
    count = reply.get("queued")
    if reply.get("tab") == tab and type(count) is int and 0 <= count <= batch_count:
        view.update(queued_rounds=count, status="queued" if count == batch_count else "partial")
    if reply.get("tab") == tab:
        batch["jobs"] = [dict(j, state="pending") for j in reply.get("jobs", [])]
        batch["queued_rounds"] = view["queued_rounds"]
        save(batch)
        view["tracked_rounds"] = len(batch["jobs"])
    return view
