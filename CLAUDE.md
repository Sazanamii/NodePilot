## ComfyUI 工作流与生图

处理 ComfyUI 工作流、节点、模型、出图、图片诊断和 LoRA 训练时，优先调用 NodePilot MCP。已知所需工具时直接调用，否则先用 nodepilot_start(goal) 获取本地资产和调用建议。复用已有查询结果。用户明确指定其他方式时遵从用户要求。

常规搭建用 compose_sdxl_workflow，自主设计用 plan_comfyui_workflow 的 graph 参数。编辑已有工作流先读 get_comfyui_workflow。交付前用 validate_comfyui_workflow 校验可拖放的 UI JSON。只搭建时传 build_only=true 给入口，避免提交出图、探测和训练。工具不可用时说明缺失能力，再选择可行方式。开发 NodePilot 源码时可直接使用常规编程工具。

工具模式默认完整直调；若服务以 `NODEPILOT_TOOL_MODE=compact` 启动，只公开 `nodepilot_start`、`nodepilot_search`、`nodepilot_describe`、`nodepilot_call`，推荐名称需经 `nodepilot_call(name, arguments)` 调用，未知参数先用 `nodepilot_describe` 加载单个定义。回退时移除该环境变量或设为 `full`，重启并刷新客户端。
