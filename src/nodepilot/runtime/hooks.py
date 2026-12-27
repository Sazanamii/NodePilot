"""Context-local guards for client sampling. No active scope in CLI or off mode."""

from contextvars import ContextVar

from .contracts import Outcome

current_call = ContextVar("nodepilot_call", default=None)


async def sample(session, **kwargs):
    scope = current_call.get()
    if scope is None:
        return await session.create_message(**kwargs)
    images = sum(getattr(m.content, "type", None) == "image" for m in kwargs["messages"])
    cost = {"llm_decisions": 1, "vision_reviews": images}
    action, decision = scope.reserve(f"sample-{scope.llm}", cost)
    scope.llm += 1
    scope.images += images
    try:
        result = await session.create_message(**kwargs)
    except BaseException:
        scope.runtime.coordinator.after(scope.task, action, decision, Outcome(state="failed"))
        raise
    scope.runtime.coordinator.after(scope.task, action, decision, Outcome(state="success"))
    return result
