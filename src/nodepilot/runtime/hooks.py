"""Context-local guards for client sampling. No active scope in CLI or off mode."""

from contextvars import ContextVar

import anyio

from .contracts import Outcome

current_call = ContextVar("nodepilot_call", default=None)


def image_count(content) -> int:
    if isinstance(content, (list, tuple)):
        return sum(image_count(item) for item in content)
    if getattr(content, "type", None) == "image":
        return 1
    nested = getattr(content, "content", None)
    if isinstance(nested, (list, tuple)):
        return sum(image_count(item) for item in nested)
    return 0


async def sample(session, **kwargs):
    scope = current_call.get()
    if scope is None:
        return await session.create_message(**kwargs)
    images = sum(image_count(getattr(m, "content", None)) for m in kwargs["messages"])
    cost = {"llm_decisions": 1, "vision_reviews": images}
    origin = "automatic" if scope.tool == "optimize_comfyui_workflow" else "internal"
    action, decision = scope.reserve(f"sample-{scope.llm}", cost, origin=origin)
    scope.llm += 1
    scope.images += images
    try:
        result = await session.create_message(**kwargs)
    except anyio.get_cancelled_exc_class():
        scope.runtime.coordinator.after(scope.task, action, decision, Outcome(state="cancelled"))
        raise
    except BaseException:
        scope.runtime.coordinator.after(scope.task, action, decision, Outcome(state="failed"))
        raise
    scope.runtime.coordinator.after(scope.task, action, decision, Outcome(state="success"))
    return result
