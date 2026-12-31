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
