"""Trusted mapping from registered operations to execution units."""

from math import prod

KINDS = {
    "submit_comfyui_workflow": "prompt",
    "start_lora_training": "training",
    "optimize_comfyui_workflow": "prompt",
    "experiment_comfyui_workflow": "experiment",
    "plan_comfyui_diagnostic_repair": "experiment",
    "probe_comfyui_workflow": "probe",
    "diagnose_comfyui_stages": "probe",
    "batch_generate_comfyui": "canvas",
    "retry_failed_generations": "retry",
}
ALWAYS = {"submit_comfyui_workflow", "start_lora_training"}


def execution_cost(tool, args, steps):
    kind = KINDS.get(tool)
    if not kind or (tool not in ALWAYS and not args.get("execute")):
        return None
    if kind == "experiment":
        n = 2 if tool == "plan_comfyui_diagnostic_repair" else prod(map(len, args["axes"].values()))
        return {"variants": n}
    if kind == "probe":
        return {"probe_runs": 1}
    if kind == "training":
        return {"training_steps": steps(args["template"])}
    return {}
