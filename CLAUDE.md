## ComfyUI 工作流与生图

处理 ComfyUI 工作流、节点、模型、出图、图片诊断和 LoRA 训练时，优先调用 NodePilot MCP。已知所需工具时直接调用，否则先用 nodepilot_start(goal) 获取本地资产和调用建议。复用已有查询结果。用户明确指定其他方式时遵从用户要求。

常规搭建用 compose_sdxl_workflow，自主设计用 plan_comfyui_workflow 的 graph 参数。编辑已有工作流先读 get_comfyui_workflow。交付前用 validate_comfyui_workflow 校验可拖放的 UI JSON。只搭建时传 build_only=true 给入口，避免提交出图、探测和训练。工具不可用时说明缺失能力，再选择可行方式。开发 NodePilot 源码时可直接使用常规编程工具。

工具模式默认完整直调；若服务以 `NODEPILOT_TOOL_MODE=compact` 启动，只公开 `nodepilot_start`、`nodepilot_search`、`nodepilot_describe`、`nodepilot_call`，推荐名称需经 `nodepilot_call(name, arguments)` 调用，未知参数先用 `nodepilot_describe` 加载单个定义。回退时移除该环境变量或设为 `full`，重启并刷新客户端。

## 画面创作与澄清

使用 nodepilot_start 时按 art_direction 和原文理解画面。明确要求优先，开放维度交给 Agent 创作。遇到 needs_input，先处理冲突和必要输入。围绕具体场景提出最多三个开放问题，允许混合、自定义、跳过，不套固定风格菜单。保留原 goal 和 clarification，将用户实际回答按字段填入 answers，再调用入口。ready 后将构图、光影、色彩与背景关系落实到提示词和工作流，不把艺术字段直接当作工具参数。

## 创作策略规划

有美术要求时复用 nodepilot_start 的 art_direction。需要选择技术方案时先用 plan_comfyui_workflow 的 strategy.preview_only 查看能力和知识。复用查询结果，用户明确参数优先。传 intent 和 strategy.selected 组合能力，预览通过后再按返回的参数搭建。复杂结构通过 graph 自主设计，直接在节点内落实艺术要求。不要把预检状态当作已经出图或验证权重兼容。

## 新建任务编排优先

新建 ComfyUI 工作流时优先调用 nodepilot_start，goal 必须逐字保留用户原话。用户明确授权才选 autonomous。收到 task_id 后优先遵循 required_action。waiting_user 时向真人提问，停止规划和写入。回答后复用原文，传 flow.task_id、flow.action=answer 和 clarification.answers。Agent 自己的创意仅放在 action=plan 的 flow.plan.intent 或 graph。只有 can_build=true 且用户要求落盘时才执行 action=build，传 flow.workflow_path。通过 validation、output_path 和 trace 报告实际完成项。用户明确指定其他做法时遵从用户要求。
