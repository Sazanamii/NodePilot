# AGENTS.md

## 通用框架

- `main.py` 只负责功能注册与分发，具体能力放在 `features/`。
- 工作流搭建、参数优化、LoRA 训练分别使用独立功能模块，不塞进 `comfyui_info.py`。
- 功能模块提供可复用 Python 函数和 `register(subparsers)`，新增后显式加入 `FEATURES`。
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

- `mcp_server.py` 只负责 MCP 协议适配，必须调用 `query_comfyui_info()`，不得复制扫描、缓存或筛选逻辑。
- 新会话询问本地 ComfyUI 插件、底模或 LoRA 时，优先使用 `get_comfyui_inventory`；用户提供关键词时同次传入，要求最新时设置 `refresh=true`。
- stdio 的 stdout 只用于 MCP 协议，禁止普通 print 或日志污染。
- 修改 `mcp.json` 后仅新会话生效；验证时使用新会话并检查真实 MCP 工具调用，不能只验证模块导入。
