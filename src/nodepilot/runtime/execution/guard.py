"""Final check at the outbound boundary, shared by direct and composed workflows."""

from ..hooks import current_call
from .cost import KINDS


def before_submit(kind, *, batch_id=None, job_id=None, nodes=None, steps=None):
    call = current_call.get()
    if call is None:
        return
    reserved = call.reserved
    if not reserved or KINDS.get(call.tool) != kind:
        return call.block("unreserved_submission")
    action, _ = reserved
    limits = call.runtime.settings.modes[call.task.mode]
    if kind == "probe" and (nodes is None or nodes > limits.max_probe_nodes):
        return call.block("over_limit:probe_nodes")
    if kind == "training" and steps != action.cost.get("training_steps"):
        return call.block("training_plan_changed")
    if kind != "retry" and call.attempts >= action.cost.get("variants", 1):
        return call.block("submission_count_exceeded")
    if batch_id and call.batch_id and call.batch_id != batch_id:
        return call.block("batch_changed")
    call.attempts += 1
    call.batch_id = batch_id
    call.job_id = job_id

    if kind in {"probe", "experiment", "prompt", "retry"}:
        call.prompt_permit = True


def consume_prompt_permit():
    call = current_call.get()
    if call is None:
        return
    if not getattr(call, "prompt_permit", False):
        call.block("unreserved_submission")
    call.prompt_permit = False
