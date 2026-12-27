# Runtime 多智能体协作任务单

先读 [架构设计](runtime.md)、[项目规范](../AGENTS.md)、[共享契约](../src/nodepilot/runtime/contracts.py) 和 [预算](../runtime.yaml)。首轮任务均已完成并接入，验证结果见 [验证报告](runtime-results.md)。任务编号用于分工及提交，不代表新增 MCP 工具。

## 第一批任务如何分配

建议先安排 4 个智能体。A 负责契约与预算，B 负责上下文和缓存，C 负责停止策略与抽样，D 负责遥测与基准。第一轮各自实现纯 Python 模块和独立测试。A 完成契约后进入第二轮，A 负责接入，B 负责工具路由，C 负责执行策略，D 负责对照评估。只有集成负责人修改共享入口。

下表的文件均相对 src/nodepilot/runtime。Protocol 是共享边界，具体实现使用独立类名。各任务可增加同职责的私有文件。测试文件按 tests/test_runtime_任务编号.py 命名，禁止多个任务同时修改 tests/test_automation.py。

| 编号 | 文件归属 | 实现目标 | 验收条件 |
|---|---|---|---|
| A0 | contracts.py、config.py、__init__.py、runtime.yaml、pyproject.toml | 统一任务 ID、预算单位、真实成本与部分成功字段。实现配置加载与校验 | 环境变量 NODEPILOT_RUNTIME_PATH、工作目录、源码根目录、安装包配置依次解析。拒绝重复键、负数和未知字段。未配置时兼容 off |
| A1 | budget/ledger.py、budget/reconciliation.py | SQLite 持久化、跨进程预占、结算和对账 | 额度为 1 时两个并发请求至多一个成功。重复提交不二次扣款。重启后保留未知任务，已发生调用不能退款 |
| B1 | context.py | 分层图摘要、分页、详情引用、敏感内容过滤 | 100 张结果默认不展开全部文件。保留 revision、prompt_id、错误节点和恢复参数。超长中文仍返回可解析对象 |
| B2 | cache.py | 规范化键、TTL、强制刷新、版本失效 | 同一文件改动后失效，跨工作区不复用。任何写操作和带令牌响应都不进入通用缓存 |
| C1 | stopping.py | 依据目标完成、无改善和重复错误终止 | 单步成功不终止整个任务。未知结果不重提。版本改变后允许重新判断 |
| C2 | sampling.py | 试片轮数、代表图、异常优先、去重 | 2 张乘 50 轮拆为 1 加 49 轮，原订单总量不变。剩余视觉预算为 0 时返回空列表 |
| D1 | telemetry.py | 记录耗时、字符、可用 token、采纳结果与清理机制 | 未知 token 为 null。禁用后无遥测落盘。stdout 无额外输出。清理不删除账本 |
| B3 | router.py | 已注册工具分类、需求路由、客户端能力回退 | 不返回关闭的工具。全量注册客户端如实报告可见工具数。不得依赖不存在的 MCP 动态接口 |
| C3 | policy.py | 模式选择、成本分级、显式任务约束 | 修改 CFG 走 quick。普通生成走 standard。仅搭建时禁止提交。实验上限和调用授权分别判断 |
| A2 | coordinator.py、execution/、hooks.py、下文各接入点 | 生命周期、预算协调、影子观察和灰度开关 | 执行入口与内部子调用无重复计费。超时能续查。关闭后原有返回类型及调用行为一致 |
| D2 | docs/runtime-results.md、tests/test_runtime_d2.py | 固定样例、对照指标和回退报告 | 分开记录真实、模拟、未知数据。未授权时只使用桩服务，报告不虚构节省比例 |

## 合并顺序

1. A0 先确定契约字段。其他人可以并行阅读接入点和编写样例。若需要变更共享接口，向 A0 提交字段名、类型、示例与兼容策略。
2. A1、B1、B2、C1、C2、D1 并行实现。B3 与 C3 只依赖约定的配置和任务语义。
3. A2 在独立集成分支合并，通过依赖注入组合各模块。先接只读调用，再接 sampling 和 GPU 提交，最后接原生批量。D2 在合并前后各运行一遍相同任务。
4. D2 报告由用户决定是否启用 enforce。未验收前保留 off。后续预算自适应属于下一阶段，先收集样本，不自动改写用户配置。

## A2 专属接入点

| 入口 | 约束 |
|---|---|
| tools/__init__.py、tools/features.py | 先应用已有功能开关。普通模式不额外增加常驻工具 |
| tools/planner.py、pose.py、quality.py 及其他 create_message 调用 | 统计真实 sampling 和图片数，处理客户端不支持及取消 |
| workflow/execution/jobs.py、probe.py、progress.py | 成本判断在提交前完成，轮询历史不重复计费。探测输出单列 |
| workflow/batch_generation/canvas_batch.py、tracking.py 和画布桥接 | 按 batch_id、prompt_id 对账，区分部分入队和真实完成，重试也需预算 |
| workflow/experiments/service.py、optimization/loop.py | 枚举前检查上限，每次发送前检查已预占金额和停止条件 |
| workflow/lora_training/ | 仅显式请求可启动，未完成训练成本建模时不做自主追加 |
| workflow/workflow_editor/、comfyui_info/ | 复用已有 revision 与快照机制。工具输出压缩不改变内部对象 |
| mcp_server.py、main.py | 保持启动和注册职责，业务决策留在 runtime 和工作流层 |

接入前用源码搜索 create_message、/prompt、queuePrompt 和训练进程入口核对遗漏。直接 CLI 与 MCP 的策略覆盖范围须在文档标明。客户端的工具描述、推理 token 以及客户端自行发起的网络请求不属于服务端可强制控制范围。

## 可直接复制的智能体任务提示词

> 负责 NodePilot 的 Runtime 任务 B1。先阅读 docs/runtime.md、docs/runtime-tasks.md、AGENTS.md 和共享契约。仅修改分配给 B1 的实现与测试文件。优先复用现有逻辑，保留公共接口，依赖缺口汇报给 A0。不要修改共享注册、启动文件或其他智能体的工作。使用独立分支或 worktree，后台操作，不弹窗。完成后做中文本地提交，不推送。交付时列出提交号、修改文件、已验证场景、未验证边界和需要集成者处理的事项。

分配时替换 B1 和文件范围。每个提交只暂存归属文件。并行工作目录分别保存缓存、临时配置和模拟任务记录，不共用真实队列或真实工作流文件。
