"""生成外部 Agent 的分发建议，不直接调用模型或执行工具。"""

ROUTES = {
    "out_of_memory": ("agent", "parameter_agent", "检查图像分辨率、批量和模型占用，先预览调整方案"),
    "interrupted": ("manual", "user", "保留已中断状态，等待用户决定是否重新提交"),
    "image_quality": ("agent", "quality_agent", "Review image findings against the user's goal"),
    "seed": ("rule", "parameters", "使用 set_seeds 填写待定种子，再校验工作流"),
    "parameters": ("agent", "parameter_agent", "对照节点 Schema 检查参数类型、范围和候选值"),
    "connections": ("agent", "connection_agent", "检查来源节点、端口索引、类型及环路"),
    "workflow_editor": ("agent", "workflow_agent", "核对节点定义和图结构，补齐所需输入"),
    "comfyui_info": ("agent", "inventory_agent", "检查 ComfyUI 根目录和环境快照"),
    "execution": ("agent", "execution_agent", "检查历史任务和执行错误，避免重复提交"),
    "lora_training": ("agent", "training_agent", "检查训练日志、退出码及权重文件"),
    "incomplete_draft": ("rule", "workflow_editor", "调用 validate_comfyui_workflow 获取完整错误"),
    "unknown_job": ("agent", "execution_agent", "核实任务 ID、队列和历史记录，暂勿重复提交"),
    "unknown_result": ("manual", "user", "无法识别任务结果，请核对来源和返回字段"),
}


def dispatch(category: str) -> dict[str, str]:
    strategy, target, action = ROUTES.get(category, ROUTES["unknown_result"])
    return {"strategy": strategy, "target": target, "action": action}
