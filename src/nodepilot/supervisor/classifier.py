from .context import Issue, Workflow


def classify(workflow: Workflow, issue: Issue) -> str:
    """优先识别业务错误码，避免把提交前的校验错误归为运行故障。"""
    if issue.code in {"missing_model", "missing_file", "dependencies_changed", "dependencies_incomplete"}:
        return "comfyui_info"
    if issue.code in {"out_of_memory", "interrupted"}:
        return issue.code
    if issue.code in {"inactive_node", "no_output"}:
        return "workflow_editor"
    if issue.code == "training_node":
        return "lora_training"
    if issue.code == "pending_seed":
        return "seed"
    if issue.code in {"invalid_link", "invalid_slot", "missing_source", "link_type",
                      "link_required", "connection_overwrite", "cycle", "not_connected"}:
        return "connections"
    if issue.code in {"invalid_type", "invalid_choice", "below_minimum", "above_maximum",
                      "invalid_seed", "unsafe_seed", "invalid_values", "parameter_not_editable"}:
        return "parameters"
    if issue.code in {"unknown_node", "invalid_schema", "unknown_input",
                      "empty_graph", "invalid_node", "missing_input"}:
        return "workflow_editor"
    if issue.code in {"incomplete_draft", "unknown_result", "unknown_job"}:
        return issue.code
    return workflow
