from ...knowledge.registry import describe, lookup
from ..parameters import load_presets
from ..capabilities.registry import catalog, discover
from ..planner.assets import _family
from ..errors import WorkflowError
from .contracts import Strategy


def apply_direction(intent, strategy: Strategy):
    """Preserve the agent's text, supplement only explicitly supplied art values."""
    updates = {}
    for key, item in strategy.art_direction.items():
        if item.state == "open":
            continue
        if item.state in ("required", "conflict") or not item.value:
            raise WorkflowError(f"Resolve art_direction.{key} before planning")
        field = {"lighting": "lighting", "environment": "scene"}.get(key, "subject")
        text = updates.get(field, getattr(intent, field))
        if item.value.casefold() not in text.casefold():
            updates[field] = ", ".join(filter(None, [text, item.value]))
    return intent.model_copy(update=updates)

def compose_intent(intent, strategy):
    selected = set(strategy.selected)
    changes = {}
    if "native_refinement" in selected:
        if intent.two_pass is False or intent.native_refine is False or intent.refine_scale != 1:
            raise WorkflowError("Native refinement conflicts with explicit scale or pass settings")
        changes.update(two_pass=True, native_refine=True)
    if "style_lora" in selected:
        changes["use_lora"] = True
    if "openpose" in selected:
        changes["use_pose"] = True
    if "regional_background" in selected and not intent.background_top.strip():
        raise WorkflowError("Provide intent.background_top for the upper 45% of the image")
    return apply_direction(intent, strategy).model_copy(update=changes)


def preflight(strategy, assets, path, intent):
    unknown = sorted(set(strategy.selected) - catalog().keys())
    if unknown:
        return dict(status="needs_input", unsupported=unknown,
                    next_step="Use graph with installed node schemas for custom capabilities.")
    if not strategy.preview_only:
        return None
    cards = discover(strategy, assets, path, bool(intent and intent.pose))
    checkpoint = assets.get("checkpoint")
    knowledge = describe(checkpoint, load_presets()) if lookup(checkpoint) else None
    return dict(status="preview", knowledge=knowledge, capabilities=cards, selected=strategy.selected,
                blocked=[c["id"] for c in cards if c["id"] in strategy.selected
                         and c["status"] in ("incompatible", "missing_nodes", "missing_asset")],
                next_step="Choose capabilities and supply intent or design a graph.")


def check_assets(options):
    for key in ("checkpoint", "lora", "pose_model"):
        value = options.get(key)
        if value and _family(value.casefold()) == "conflict":
            raise WorkflowError(f"Possible non-SDXL {key}: {value}")
