"""Normalize ComfyUI failures without forwarding prompts, tensors or tracebacks."""

VALIDATION_CODES = {
    "required_input_missing": "missing_input", "bad_linked_input": "invalid_link",
    "return_type_mismatch": "link_type", "value_not_in_list": "invalid_choice",
    "value_smaller_than_min": "below_minimum", "value_bigger_than_max": "above_maximum",
    "invalid_input_type": "invalid_type", "prompt_no_outputs": "no_output",
    "invalid_node_type": "unknown_node",
}
ASSET_FIELDS = {"ckpt_name", "lora_name", "control_net_name", "vae_name", "unet_name", "clip_name"}


def submission_errors(payload):
    errors = []
    nodes = payload.get("node_errors")
    for key, group in nodes.items() if isinstance(nodes, dict) else ():
        if not isinstance(group, dict) or not isinstance(group.get("errors"), list):
            continue
        for problem in group["errors"]:
            if not isinstance(problem, dict):
                continue
            extra = problem.get("extra_info")
            field = str(extra.get("input_name", "")) if isinstance(extra, dict) else ""
            kind = str(problem.get("type", ""))
            code = VALIDATION_CODES.get(kind, "prompt_rejected")
            if code == "invalid_choice" and field in ASSET_FIELDS:
                code = "missing_model"
            errors.append(dict(node_id=str(key), class_type=str(group.get("class_type", "")),
                               field=field, code=code, server_code=kind,
                               message=str(problem.get("message", "节点校验失败"))[:400]))
    if not errors:
        problem = payload.get("error")
        if isinstance(problem, dict):
            kind = str(problem.get("type", ""))
            errors.append(dict(node_id="", field="", code=VALIDATION_CODES.get(kind, "prompt_rejected"),
                               server_code=kind, message=str(problem.get("message", "工作流被拒绝"))[:400]))
    return errors


def execution_errors(status):
    errors = []
    for entry in status.get("messages") or []:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2 or not isinstance(entry[1], dict):
            continue
        event, data = entry
        if event not in ("execution_interrupted", "execution_error"):
            continue
        kind = str(data.get("exception_type", ""))
        message = str(data.get("exception_message", "")).strip()
        if event == "execution_interrupted":
            code, message = "interrupted", "任务已中断，不自动重试"
        elif "outofmemoryerror" in kind.lower() or "cuda out of memory" in message.lower():
            code, message = "out_of_memory", "内存或显存不足，请检查分辨率、批量和模型占用"
        elif kind.endswith("FileNotFoundError"):
            code, message = "missing_file", "文件不存在，请核对该节点引用的本地资源"
        else:
            code = "execution_error"
        errors.append(dict(node_id=str(data.get("node_id", "")), field="",
                           class_type=str(data.get("node_type", "")), code=code,
                           exception_type=kind, message=(message or kind or "节点执行失败")[:400]))
    return errors
