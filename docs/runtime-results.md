# Runtime 首轮接入与验证

本轮仅验证本地 stdio 和模拟执行。默认配置保持 `off`。没有真实生成、训练、模型请求或客户端 Token 计量。

## 如何试用和回退

MCP 启动时依次查找环境变量 `NODEPILOT_RUNTIME_PATH`、工作目录、源码项目根、安装目录的 `share/nodepilot/runtime.yaml`。环境变量指向具体文件。显式路径无效或配置错误会停止启动。没有找到默认文件时保持关闭。修改后重启 MCP 会话即可。CLI 和直接导入工作流函数的行为不变。

| rollout | 行为 |
|---|---|
| `"off"` | 走原 FastMCP 服务，不创建运行时账本、统计库或详情引用 |
| `observe` | 执行一次原调用，可单独设置 `telemetry.enabled: true` 记录实际字符数、采样次数和单步策略拟拦截次数。不模拟跨调用余额，不写预算账本 |
| `enforce` | 启用本地 SQLite 账本、动作去重、只读缓存及客户端按需摘要。建议先用独立工作目录和模拟任务验证 |

回退时将 rollout 改为带引号的 `"off"` 并重启。保留工作目录下的 `.nodepilot/runtime/ledger.db`。回退不会取消排队任务，关闭后的调用绕过账本，不能把回退当成重试。开启统计才会写 `metrics.db`，在统计读写时清理过期记录。

## 客户端关联

仅适用于一个可信用户独占的本地 stdio 工作区。MCP 客户端在请求的 `_meta.nodepilot` 中传入元数据，工具参数保持原样。例如使用 Python MCP 客户端读取已存在的工作流。

~~~python
args = {"workflow_path": "examples/jk-v-sign-baseline.json"}
meta = {"task_id": "review-019", "action_id": "read-1", "detail": "summary"}
result = await session.call_tool("get_comfyui_workflow", args, meta={"nodepilot": meta})
view = result.structuredContent
if view.get("detail_ref") and isinstance(view.get("nodes"), dict):
    page = {"task_id": meta["task_id"], "detail_ref": view["detail_ref"],
            "path": ["nodes"], "offset": view["nodes"].get("next_offset", 0)}
    result = await session.call_tool("get_comfyui_workflow", args, meta={"nodepilot": page})
~~~

- 同一目标复用 task_id。每个动作使用不同的 action_id，重试同一动作时复用原 ID 和参数。ID 由客户端建立，不能作为身份认证。未传 ID 时生成单次标识，无法跨请求累计或阻止另一次提交。仅搭建时每次传 `build_only: true`，强制模式拦截提交、训练和执行型批量操作。
- 服务端使用 runtime.yaml 的 default_mode。客户端无法自行上调额度。标准模式实验组合上限为 0。需要实际执行六组实验时，在隔离的测试配置中选择 experiment。预览不消耗额度。
- 只有显式指定 task_id 和 detail 才返回摘要。支持工作流读取、单节点定义、节点搜索、批量状态、单任务状态和本地图像检查。库存保留原 compact 及快照机制。详情页复用相同工具、任务和有效参数，path 只允许字典键和数组索引。若单项过大，按 expand 继续下钻。详情只在进程内保留，最多 16 个任务与工具组合，每组 16 份，淘汰或重启后需重新读取。
- 开启统计后，客户端可在 `_meta.nodepilot` 中传入布尔值 `accepted`，写入对应 task_id 与 action_id 的采纳反馈；重复同一动作只保留一条事件并更新该字段。Python 端也可调用 SQLiteTelemetry.feedback(task_id, action_id, accepted)。`accepted` 类型错误时拒绝该次运行时调用。
- 读缓存覆盖工作流摘要和本地节点定义。按文件内容、路径、参数及实例隔离，最多 128 项，有效期 60 秒。refresh 绕过已缓存结果并写回新结果。状态、队列、提交和画布写入凭据不缓存。大文件仍需读取并计算摘要。
- 同步工作流工具在线程池中执行，避免本地扫描、文件校验和 HTTP 等待阻塞同进程的其他 MCP 调用，异步 sampling 工具仍在事件循环中运行。
- 规划、姿态、修复、视觉共四个采样点在调用客户端前记账。视觉按实际图片条数计费，包含列表内容与嵌套工具结果中的图片，客户端取消记为取消并保留已发生消耗。外层提交仅登记一次动作，实验按组合预占，探测按运行预占。整批原订单保留原轮数。遇到 pending 先使用返回的 prompt_id、batch_id 或 job_id 查询原任务，不能自动重发。未知预占保留到显式对账，可通过 Python 的 SQLiteLedger.reconcile 或 reconcile_unknown 接入。强制模式下，同任务的批次状态、单任务状态和训练任务查询返回终态时，按 prompt_id、batch_id 或 job_id 自动确认未知预占并释放剩余预占，累计记录的实际消耗。运行中、超时、未跟踪、业务 ID 冲突或缺少业务 ID 时继续保留。
- 目前工具候选路由、目标模式推荐、停止条件、试片轮次和异常抽样提供 Python 接口。原生队列不会自动拆批，MCP 工具总数不变。结算回执区分成功、达到目标、无改善、失败和取消，保留版本与错误指纹供停止策略使用；强制模式下协调器按任务读取账本回执，自动动作在达到目标、无改善、重复错误或存在未对账结果时停止或返回 pending。未配置 GPU 时间和准确的额外出图预算前，强制模式下多轮自动优化返回 pending。仅在明确调用训练入口时启动训练。训练入口按本地模板的 max_train_steps 预占 training_steps，模板步数无法读取或缺失时强制模式返回 pending；模式配置新增 max_gpu_seconds、max_training_steps 和 max_probe_nodes，探测节点数超限时拒绝，可选 GPU 设备计量的接入边界见下文。

## 执行与并发边界

| 代码位置 | 职责 |
|---|---|
| [MCP 适配器](../src/nodepilot/tools/runtime.py) | 注册工具、解析元数据、处理缓存和摘要、传递调用上下文 |
| [成本映射](../src/nodepilot/runtime/execution/cost.py) | 统一声明实际执行类型。阶段诊断复用探测预算，诊断修复按两组对照预占 |
| [生命周期](../src/nodepilot/runtime/execution/lifecycle.py) | 预占、停止判断、提交前失败释放、已尝试提交的未知状态保留 |
| [执行保护](../src/nodepilot/runtime/execution/guard.py) | 在探测、实验、重试、画布队列和训练的实际提交边界校验。每次 HTTP 提交消费一次许可 |
| [回执解释](../src/nodepilot/runtime/execution/outcomes.py) | 区分成功、取消、无改善、错误和结果未知，排除缺失或重复的批次记录 |
| [账本](../src/nodepilot/runtime/budget/ledger.py) 与 [对账](../src/nodepilot/runtime/budget/reconciliation.py) | 事务预占、父子动作、部分回执和终态合并。原有 nodepilot.runtime.budget 导入仍有效 |
| [工作流锁](../src/nodepilot/workflow/workflow_editor/locking.py) | 同一用户临时目录下，按规范化输出路径加进程锁。提交前重读源版本，冲突时重新读取并重建补丁 |

- 新增能触发 GPU 操作的工具时，同步补充成本映射、最终提交保护和模拟测试。普通工具内间接调用也要验证。预览不发起提交。动作来源由服务端指定。自动优化先判断已有结果，子采样独立扣费。账本首次打开时为旧表补充父动作列。迁移后请统一使用同一版本的服务进程。
- 仅有单个 prompt 的终态不能结算整个批次。带 batch_id 的未知预占需要同一批次的完整终态回执。多 prompt 且没有批次号时，已知结果在 SQLite 中逐个保留。没有业务 ID 的未知请求需要人工核对。已确认的用户订单不会因停止策略自动取消。
- 文件锁适用于共同使用该协议的 NodePilot 进程。外部编辑器和其他用户目录不受这把锁控制。只读缓存用文件身份、大小和时间戳复用内容哈希，最长 60 秒。对保留所有元数据的外部写入可能存在短暂陈旧。写入前的版本校验始终使用完整工作流。
- 对缺少全部三项扩展限额的旧版 v1 配置，加载时将 max_training_steps、max_gpu_seconds、max_probe_nodes 补为 0，不写回配置。部分缺项仍视为配置错误。旧配置如需开启探测或训练，请先显式设置对应额度。

### 设备时间

[GpuMeter](../src/nodepilot/runtime/execution/timing.py) 仅由服务端通过 RuntimeMCP 构造参数 gpu_meter 注入。强制模式下，estimate 返回整次操作的正整数秒估算，无法估算时返回 pending。收到完整终态后，measured 可返回实际设备秒数。账本向上取整扣减，同一动作只替换估算一次。实际超额保留真实数值，不自动终止已运行的外部作业。

默认没有注入硬件计量器，max_gpu_seconds 不会单独限制真实硬件运行时间。可用的 ComfyUI 任务时间记录为 execution_ms，缺少可靠数据时留空。设备接口使用模拟计量器验证，未对真实显卡和训练进程进行计量测试。

## 固定样例对照

在项目根执行 `.venv/Scripts/python tests/test_runtime_d2.py`。字符数按 Python 的 json.dumps、ensure_ascii=False 计算，只统计业务对象，不包含 MCP 封装。工作流样例同时检查首次未命中及再次命中后原始数据一致。

| 样例 | 来源 | 原始字符 | 摘要字符 |
|---|---|---:|---:|
| CFG 所在节点 | 本地基线 UI 文件 | 583 | 583 |
| 姿态工作流清单 | 本地 v2 UI 文件 | 1852 | 786 |
| 100 个图片条目 | 模拟 | 7547 | 524 |
| 长中文诊断 | 模拟 | 4143 | 410 |
| 六组实验记录 | 模拟 | 345 | 345 |

首版六组记录分页后达到 392 字符。调整后若摘要比原结果长，普通小结果保留原样。节点候选等明确受限的集合仍按上限处理。这里没有计算真实 Token 节省比例。真实任务的完成时间中位数、P95、GPU 秒数、采纳率与真实重复提交率仍缺少样本。

## 回归命令

~~~powershell
.venv/Scripts/python -m unittest discover -s tests -p "test_runtime_*.py"
.venv/Scripts/python -m unittest discover -s tests
~~~

测试包含临时目录下的进程并发、重启读取、真实 stdio 分页、模拟提交与模型采样。真实队列和真实图像质量不在本轮测试范围内。
