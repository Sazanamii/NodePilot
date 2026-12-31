# AGENTS.md

## ComfyUI 工作流与生图

处理 ComfyUI 工作流、节点、模型、出图、图片诊断和 LoRA 训练时，优先调用 NodePilot MCP。已知所需工具时直接调用，否则先用 nodepilot_start(goal) 获取本地资产和调用建议。复用已有查询结果。用户明确指定其他方式时遵从用户要求。

常规搭建用 compose_sdxl_workflow，自主设计用 plan_comfyui_workflow 的 graph 参数。编辑已有工作流先读 get_comfyui_workflow。交付前用 validate_comfyui_workflow 校验可拖放的 UI JSON。只搭建时传 build_only=true 给入口，避免提交出图、探测和训练。工具不可用时说明缺失能力，再选择可行方式。开发 NodePilot 源码时可直接使用常规编程工具。

## 通用框架

- `main.py` 只负责功能注册与分发，具体能力放在 `workflow/`。
- 工作流搭建、参数优化、LoRA 训练分别使用独立功能模块，不塞进 `workflow/comfyui_info/`。
- 功能模块提供可复用 Python 函数和 `register(subparsers)`，新增后显式加入 `WORKFLOWS`。
- 只有至少两个真实功能复用同一段逻辑时才提取公共模块，不提前创建空分层。

## 环境快照

- 当前查询只扫描本地目录，禁止引入服务启动或 HTTP 节点查询。
- `collect_comfyui_info()` 只返回完整扫描结果，不隐式读写缓存。
- 普通 CLI 命令始终刷新 JSON/Markdown 快照；`--cached` 优先复用，缓存无效或根目录不匹配时自动重扫。
- 仅确认环境可读和完整性时使用 summary；明确选模型、选插件或准备画图时直接 compact，禁止先调用 summary。
- compact 支持 `--keyword`，用户给出关键词时必须在同一次调用筛选；compact 不携带 summary 字段。
- full 只返回本地完整报告路径，禁止把完整 JSON 或 Markdown 正文输出给 Agent。
- 缓存复用必须保留快照时间和状态；用户要求最新时去掉 `--cached`。
- 保持控制台与模块入口一致；变更后验证缓存回退、根目录匹配、三级输出、构建和安装后命令。

## MCP 接入

- `mcp_server.py` 只负责创建和启动服务，`tools/` 按业务注册 MCP 工具。环境查询必须调用 `query_comfyui_info()`，不得复制扫描、缓存或筛选逻辑。
- 新会话询问本地 ComfyUI 插件、底模或 LoRA 时，优先使用 `get_comfyui_inventory`；用户提供关键词时同次传入，要求最新时设置 `refresh=true`。
- stdio 的 stdout 只用于 MCP 协议，禁止普通 print 或日志污染。
- 修改 `mcp.json` 后仅新会话生效；验证时使用新会话并检查真实 MCP 工具调用，不能只验证模块导入。

## 工具模式

- `NODEPILOT_TOOL_MODE` 未设置或为 `full` 时保持完整模式，直接调用已启用工具；为 `compact` 时只公开 `nodepilot_start`、`nodepilot_search`、`nodepilot_describe`、`nodepilot_call`。
- 精简模式下，入口推荐的逻辑工具名通过 `nodepilot_call(name, arguments)` 调用；参数不清楚时先调用 `nodepilot_describe` 获取单个完整定义，不要假设隐藏业务工具可直接调用。搜索、描述和转发沿用原功能开关、运行时预算、版本校验与返回结构。
- 回退时删除环境变量或设为 `full`，重启 MCP 并刷新客户端，不改 `features.yaml`、`runtime.yaml` 或已排队任务。基线见 [P0 结果](docs/P0-results.md)。

## 工作流编辑

- 工作流文件使用可拖入画布的 ComfyUI UI 0.4 JSON。执行协议仅在内存中转换。保留手动布局和控件，草稿待填种子用 set_seeds 统一写入。
- `workflow/workflow_editor/` 统一拥有 Schema 缓存、图摘要、参数校验和 Patch；CLI 与 MCP 只做适配，不复制业务逻辑。
- 节点搜索返回少量候选，完整 Schema 按单个节点获取；无 node_id 的工作流读取只返回精简清单。
- 参数保持 JSON 原生类型，禁止用 `set_parameters` 覆盖连接；校验错误必须定位 node_id/field/code。
- Patch 先整批校验再原子写入；默认派生 `.edited.json`，已有文件只有显式 `overwrite=True` 才能覆盖，支持 base_hash 防陈旧修改。
- `/object_info` 缓存在 `.nodepilot/object-info.json`；静态校验覆盖输入、参数、连线、环路和待填种子，不保证插件运行兼容。
- 后续顺序固定为：接线与图校验 → 增删节点 → 执行闭环 → 当前画布桥接 → 高级编排；每阶段复用同一 Patch，不另建平行实现。


## 本机 LoRA 强度

参见 [LoRA 设置和对照记录](docs/lora-guide.md)。规划时同时提供 checkpoint 和 lora，未指定强度时省略两路参数，按 lora_guide 选档。用户明确设置优先。

## 动漫线条

参考 [本机线条对照](docs/linework.md)。Animagine 默认按目标尺寸同尺寸精修，可手调，避免 F、H 组合。

## 自主设计工作流

按目标选结构。常规生成可用 compose_sdxl_workflow。需要分支混合、区域条件、特殊后处理或独立中间图时，用 search_comfyui_nodes 和 get_comfyui_node_schema 确认本机节点，再给 plan_comfyui_workflow 传 checkpoint 和 graph。参见 [分支示例](examples/agent-graph.json)。仅在 status=ready 后按返回的 tool、arguments 加 workflow_path 保存，检查 warnings。省略未指定的采样参数，让 Python 应用本地预设。

## 画面创作与澄清

使用 nodepilot_start 时按 art_direction 和原文理解画面。明确要求优先，开放维度交给 Agent 创作。遇到 needs_input，先处理冲突和必要输入。围绕具体场景提出最多三个开放问题，允许混合、自定义、跳过，不套固定风格菜单。保留原 goal 和 clarification，将用户实际回答按字段填入 answers，再调用入口。ready 后将构图、光影、色彩与背景关系落实到提示词和工作流，不把艺术字段直接当作工具参数。

## 创作策略规划

有美术要求时复用 nodepilot_start 的 art_direction。需要选择技术方案时先用 plan_comfyui_workflow 的 strategy.preview_only 查看能力和知识。复用查询结果，用户明确参数优先。传 intent 和 strategy.selected 组合能力，预览通过后再按返回的参数搭建。复杂结构通过 graph 自主设计，直接在节点内落实艺术要求。不要把预检状态当作已经出图或验证权重兼容。

## 新建任务编排优先

新建 ComfyUI 工作流时优先调用 nodepilot_start，goal 必须逐字保留用户原话。用户明确授权才选 autonomous。收到 task_id 后优先遵循 required_action。waiting_user 时向真人提问，停止规划和写入。回答后复用原文，传 flow.task_id、flow.action=answer 和 clarification.answers。Agent 自己的创意仅放在 action=plan 的 flow.plan.intent 或 graph。只有 can_build=true 且用户要求落盘时才执行 action=build，传 flow.workflow_path。通过 validation、output_path 和 trace 报告实际完成项。用户明确指定其他做法时遵从用户要求。
