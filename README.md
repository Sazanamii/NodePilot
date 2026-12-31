# NodePilot

**用自然语言搭建 ComfyUI 工作流，把每个节点留给你调整。**

NodePilot 通过 MCP 把 AI 助手接入本地 ComfyUI。你描述想要的画面，助手结合本机模型和节点设计工作流。生成的 UI JSON 可以直接拖进 ComfyUI，继续调参数、改连线，或让助手接着修改。也可以通过 CLI 使用。

> 试试这样说：“帮我搭一个蓝天草原的动漫工作流。人物站在画面右侧，左边留给草原。每次换一点镜头和光线，初稿和精修图分别保存。先给我看工作流，不出图。”

## 项目亮点

- **按本机环境搭建**。查询已安装的节点、底模、LoRA 和 ControlNet，保存前检查节点参数、端口类型与连线，提前发现缺失依赖。
- **让用户决定画面能变多少**。创作提问支持「一致、均衡、多样、探索」四种选择。比如固定人物位置和服装，把云层、光影和镜头留给助手发挥。
- **从中间节点排查画质问题**。想知道脸部在哪一步变糊，可以对比两次采样的结果，也可以指定节点解码中间图。探测保留原工作流，视觉模型审查按需开启。
- **搭建与执行分开**。只搭建时用 `build_only=true`，无需排队出图。确认方案后可分轮生成、追踪任务，也能通过独立的 sd-scripts 训练 LoRA。

[安装](#安装) · [Agent 调用入口](#agent-调用入口) · [搭建前澄清需求](#搭建前澄清需求) · [工作流编辑与执行](#ui-工作流编辑和执行)

## 新建工作流的任务编排

用 `nodepilot_start` 开始新建任务。把用户原话放在 `goal`，不要把 Agent 构思的画风、人物或镜头补进原文。后续每次调用沿用同一原文和返回的 `task_id`。新建任务优先遵循 `required_action`，旧的 steps 是可直调模式的提示。编排路径不会排队、训练或请求模型。

| 阶段 | 继续方式 |
| --- | --- |
| waiting_user | 向用户展示 questions。取得回答后传 `flow={"task_id":"…","action":"answer"}` 与顶层 `clarification.answers`。可明确回答“跳过”。禁止用 Agent 的猜测填充答案 |
| confirmed | 使用 action=plan。flow.plan 放 checkpoint、intent、selected、lora、pose_model 等，或传 checkpoint 和 graph。只给底模时可先查看预检结果 |
| planned | 核对 proposal 和 can_build，只有允许保存时才传 action=build 与 flow.workflow_path。使用新文件名，禁止自动覆盖。可在 plan 指定 flow.seed，否则未设种子时由服务端补齐 |
| built | 文件已生成，校验未通过或中断。可用 action=validate 重新检查，禁止重复提交 build |
| completed | 查看 output_path、validation 与 trace，确认交付内容 |
| failed | 写入结果需人工核对，禁止自动重复写入 |

例如用户只要求搭建时，处理提问后的规划请求如下。实际使用请替换任务编号、原文、模型和创作描述。

```json
{
  "goal": "春天花田的少女，只搭建工作流，不用实际跑",
  "build_only": true,
  "flow": {
    "task_id": "替换为入口返回值",
    "action": "plan",
    "plan": {
      "checkpoint": "animagine-xl-4.0-opt.safetensors",
      "intent": {"subject": "girl standing in a blooming spring meadow"},
      "selected": ["native_refinement"]
    }
  }
}
```

普通组合方案自动预检节点、权重和模型卡，启用实验经验时读取匹配摘要。自定义 graph 保留手动设计，跳过普通组合器的候选检索。用 action=status 读取原文、答案、方案与最近 40 条事件。action=cancel 结束尚未完成的对话任务，不删除文件、不终止正在处理的调用。任务保存在本机单用户 MCP 进程内，最多 64 个，重启或淘汰后需重新开始。不同请求使用独立任务编号。

- `NODEPILOT_ORCHESTRATION=guided` 为默认模式，保留直接调用，只有通过 flow 的调用纳入任务记录。
- `NODEPILOT_ORCHESTRATION=strict` 适合专用搭建会话，隐藏并拒绝直接调用写入、执行和训练类工具。新建工作流由 flow 分派。切换环境变量后重启服务，其他会话仍可用 guided 编辑或生成。
- 严格模式检查调用顺序，不验证用户身份。服务无法独立核实客户端传入的原话与答案是否出自真人，无法限制外部脚本或其他服务。只预览时不可使用 build。

## Agent 调用入口

在工作区或 NodePilot 仓库根目录启动 Agent。Codex 与 Kimi Code 的项目指导见 AGENTS.md，Claude Code 见 CLAUDE.md。MCP 初始化同时返回服务指导。重启 MCP 并让客户端刷新工具列表后，在新会话中测试。

任务明确时直接调用对应工具。不确定从哪里开始时，调用 `nodepilot_start`，例如传入 `{"goal":"搭建一个带柔光混合分支的动漫工作流","build_only":true}`。创建任务已包含本地库存，按需通过 keyword 过滤。返回的 next_tool 和 steps 只推荐启用的工具，不自动执行操作。build_only 在这里约束推荐，调用方仍需遵守用户的执行范围。该入口使用本地关键词判断，无需额外模型调用。

对比客户端时记录 version、schema_id、tool_count 和实际首个工具名。相同版本、功能开关和依赖环境下应看到相同的工具签名。看不到 nodepilot_start 或规划接口缺少 graph 时检查启动路径并重连。客户端是否加载指导和首选工具取决于客户端及所用模型，服务端只能观察到发往本服务的请求。

## 工具模式：完整与精简

`NODEPILOT_TOOL_MODE` 控制首次 `tools/list` 的展示方式，未设置时为 `full`，非法值会让服务拒绝启动。切换后需要重启 MCP 并刷新客户端工具列表。该模式与 `features.yaml`、`runtime.yaml` 的 `rollout` 相互独立。

- `full`：保留全部已启用工具，名称、签名、直接调用和返回结构不变。
- `compact`：只公开 `nodepilot_start`、`nodepilot_search`、`nodepilot_describe`、`nodepilot_call` 四个入口。`nodepilot_start` 的 `steps` 和 `next_tool` 仍是逻辑工具名，并通过 `next_call` 指向 `nodepilot_describe`；搜索用于发现名称，描述一次加载单个工具的完整输入定义，已知名称和参数时可直接通过 `nodepilot_call(name, arguments)` 调用。精简目录由已启用工具生成，关闭的工具在搜索、描述、转发和直接调用中均不可达。
- 回退：删除 `NODEPILOT_TOOL_MODE` 或设为 `full`，重启 MCP 并刷新客户端。模式切换不修改功能开关或运行时预算，也不会取消已排队任务。

离线基线、验证范围和指标见 [P0 结果](docs/P0-results.md)。

## 搭建前澄清需求

通过 `nodepilot_start` 新建工作流时，读取 `art_direction` 中的主题、主体、构图、光影、色彩、环境、风格和细节。用户未指定的维度默认开放。Agent 结合原文设计画面，将要求落实到提示词、模型、画幅、姿态控制和节点连接。在 guided 模式直接调用业务工具会跳过问答。

例如“搭建站在海边的动漫少女工作流”可围绕情绪、人物与海面的比例、光色关系提问。Agent 根据海边场景组织语言，允许用户混合方向、自定义或跳过。不要展示固定画风菜单。每轮最多三题，最多两轮。收到 `needs_input` 时暂停执行，必要信息不足时等待补充。

续接时保留原始 `goal`、`build_only` 和返回的 `clarification`，只更新用户回答的字段。例如在 `answers` 中合并以下内容。

```json
{
  "theme": "毕业前最后一个夏天",
  "composition": "人物在右下角，海面占大半画幅",
  "color": "灰蓝中带一点橘红",
  "lighting": "低角度夕阳在水面反射"
}
```

- `mode` 控制提问频率。默认 `auto` 按需求判断，`interactive` 主动引导，`autonomous` 跳过可选问题。明确自由发挥时不追问创意偏好。
- `creative_freedom` 控制创作尺度。默认 `creative`，也可传 `strict`、`balanced` 或 `experimental`。使用自由度时继续遵守已确认约束。
- `controls` 可按维度标记 `locked`、`preferred`、`open`、`required` 或 `conflict`。例如 `{"color":"preferred","style":"open"}`。冲突或必需信息优先。解析器仅提取常见线索，外部 Agent 应结合完整原文校对。缺少的信息不要自行标为禁止更改的条件。
- 问题的 `fields` 可合并多个维度，按实际回答拆分。答案填文字，选项编号由 Agent 转换。补充原话累计写入 `additional_requirements`，取消时传 `cancelled=true`。重启 MCP 并刷新客户端工具清单后使用。
- 状态由客户端保管。服务端不调用额外模型，不自动将艺术字段作为业务工具参数，也不会因创意回答自动提交出图。

## 从美术要求到技术方案

在既有 `plan_comfyui_workflow` 中传入可选的 `strategy`。策略模式不调用模型，不提交 GPU 作业。已有明确方案时可直接传 `intent` 和 `strategy.selected`。需要检查本地候选能力时先预检。

```json
{
  "goal": "海岸逆光，线条清晰",
  "checkpoint": "animagine-xl-4.0-opt.safetensors",
  "strategy": {
    "preview_only": true,
    "art_direction": {
      "details": {"state": "locked", "value": "clean lines"},
      "lighting": {"state": "preferred", "value": "sunset backlight"}
    }
  }
}
```

预检需要可读的 ComfyUI 节点定义或指定 `object_info_path`。最多返回五张能力卡、三项推荐和选中底模的知识摘要。可选 `strategy.include_history=true` 检索偏好。已禁用经验模块时不可检索。预检只核对节点和加载器列表，`unverified` 表示尚无可靠匹配信息，文件名无法证明实际权重内容。

根据预检结果，在同一请求中删除 `preview_only`，加入顶层 `intent`（例如 `{"subject":"woman on the coast"}`）和 `strategy.selected`（例如 `["native_refinement"]`）。主题、主体、构图、色彩、风格和细节补充主体提示词，背景与光影分别进入 scene 和 lighting。Agent 需先处理负向条件、翻译和语义冲突，开放项由 Agent 补全。最终以预览中的节点、参数及校验结果为准。

| 能力 | 额外输入与边界 |
| --- | --- |
| text_to_image | SDXL 基础图，需 checkpoint 和 intent.subject |
| native_refinement | 同尺寸双采样，分别保存两轮，不与放大或强制单轮组合 |
| style_lora | 提供 lora，沿用本机强度卡和用户覆盖 |
| openpose | 提供 pose_model 和 intent.pose 或 pose_image，普通参考图需要预处理节点 |
| regional_background | 提供 intent.background_top，作用于画面上方 45% |

收到 `ready` 后按返回工具与参数补上新文件路径，生成可编辑 UI JSON 并校验。复杂区域控制、特殊插件及自定义分支仍走 `graph`，由 Agent 在图内显式实现节点和提示词，不与非空 selected 混用。

模型卡位于 [knowledge](src/nodepilot/knowledge/checkpoints.yaml)，参数值来自 [presets.yaml](presets.yaml)。仅 Animagine XL 4.0 Opt 收录了本机单种子对照证据。检查 sampling 各阶段的 sources 判断参数是否来自用户、Agent、预设或节点默认值。实验保存时记录采样与尺寸上下文，预检从最近修改的 100 份评价中按模型文件名组合筛选，最多返回 3 条参数摘要，不发送图片、评论或原提示词。历史偏好不自动改写参数。

## 按需启用 MCP 工具

编辑 [features.yaml](features.yaml) 后重启 NodePilot MCP 服务，并让客户端刷新工具列表或新建会话。仓库的 features.yaml 已开启全部工具，包括视觉审查与自动迭代。关闭的工具不会注册，Agent 也不能通过 MCP 直接调用它们。

| 配置项 | 控制的 MCP 工具 |
| --- | --- |
| inventory | 本地环境清单 |
| workflow_planner | 自然语言工作流规划 |
| workflow_editor | 组合工作流、插入增强、节点搜索、文件编辑与校验 |
| canvas_bridge | 实时画布读取、修改和备份恢复 |
| dependencies | 创建与核对依赖清单 |
| lora_training | LoRA 模板、训练规划、启动与查询 |
| execution | 提交生图、任务查询和进度通知 |
| supervisor | 错误审查、修复规划和修复 |
| image_quality.enabled | 图片检查与视觉审查总开关 |
| image_quality.python_check | 本地批量检测工具 inspect_comfyui_images |
| image_quality.vision_review | 视觉审查工具 review_comfyui_image |
| optimization.enabled | 优化历史查询和自动迭代总开关 |
| optimization.auto_regenerate | 允许注册自动迭代工具 optimize_comfyui_workflow |

只需本地检查时，关闭 image_quality.vision_review 和 optimization 的两个开关。完全关闭图片检查时把 image_quality.enabled 设为 false。若只需读取历史，可以单独开启 optimization.enabled。自动迭代需同时开启 optimization 的两个开关、image_quality 的三个开关和 execution。即使注册了自动迭代工具，仍需调用时传入 execute=true 和 use_vision=true。视觉审查只有在 use_vision=true 时才会请求模型看图。关闭视觉审查不影响文字规划和连线决策的模型调用。

配置按 NODEPILOT_FEATURES_PATH 环境变量、服务工作目录的 features.yaml、源码项目根目录、安装包默认配置的顺序查找，使用第一份匹配文件。建议在 MCP 客户端的 env 中指定绝对路径，避免启动目录变化导致加载错误。配置文件必须包含 features 映射，未指定字段使用默认值。请使用不带引号的 true 或 false。指定路径不存在、键重复或拼写错误时服务拒绝启动。

这些开关控制 MCP 入口。CLI 和 Python 函数可独立使用，其他工具仍可复用内部模块。例如关闭 workflow_editor 后，画布桥接仍可使用底层 Patch 引擎，若要禁止实时画布编辑请同时关闭 canvas_bridge。

## 按需组合工作流

[主体、场景与细节组合](templates/README.md) 提供小型参数示例。MCP 工具 `compose_sdxl_workflow` 按需求创建节点和连线，输出可编辑的 UI 草稿。

## 安装

要求 Python 3.11+。安装时会同时安装 PyYAML 与官方 Python MCP SDK。

```bash
git clone https://github.com/Sazanamii/NodePilot.git
cd NodePilot
python -m pip install -e .
```

## MCP：让新对话中的 Agent 发现工具

NodePilot 提供 `get_comfyui_inventory(keyword=None, refresh=False)` 工具，直接返回插件、底模和 LoRA 分类清单。默认复用缓存；用户提供关键词时在同次调用中筛选；要求最新结果时设置 `refresh=true`。

在 `~/.kimi-code/mcp.json` 中注册 stdio 服务（Windows 示例）：

```json
{
  "mcpServers": {
    "nodepilot": {
      "command": "C:\\path\\to\\NodePilot\\.venv\\Scripts\\python.exe",
      "args": ["-m", "nodepilot.mcp_server"],
      "cwd": "C:\\path\\to\\NodePilot",
      "env": {
        "COMFYUI_ROOT": "D:\\ComfyUI"
      },
      "deferred": true
    }
  }
}
```

`deferred: true` 启用工具定义的渐进式披露：新会话先获得工具名称，模型判断相关后再通过 `select_tools` 加载完整参数 Schema，减少初始上下文。客户端不支持按需加载时可改为 `false`。

也可使用安装后的 `nodepilot-mcp` 作为 `command`。建议使用虚拟环境中 Python 的绝对路径，避免 Agent 客户端的 `PATH` 与终端不一致。`cwd` 决定 `.nodepilot` 快照的保存位置；用户级配置位于 `~/.kimi-code/mcp.json`，可供不同项目的新会话使用。

**修改 MCP 配置后必须新建会话。**Agent 询问 ComfyUI 插件、底模或 LoRA 时，应优先调用此工具，而不是重复遍历文件。工具通过 `COMFYUI_ROOT` 定位安装目录，ComfyUI 服务无需启动。

## UI 工作流编辑和执行

### 补齐缺失连线

MCP 工具 `auto_connect_comfyui_workflow` 默认只预览。传入 `workflow_path`，检查返回的 `gaps` 和 `proposed_count`，再用 `apply=true` 并把预览的 `revision` 作为 `base_hash` 提交。CLI 示例：

```powershell
$preview = nodepilot workflow-connect --workflow draft.json --json | ConvertFrom-Json
$preview.gaps | Format-List
nodepilot workflow-connect --workflow draft.json --apply --base-hash $preview.revision --out connected.json
```

只处理当前图中未连接的必填端口，跳过禁用、旁路节点、普通控件和可选输入。排除自身和下游节点。现有连接保持不变，缺少来源时不会自动新增节点。

| gaps 中的 reason | 处理方式 |
| --- | --- |
| unique | 唯一精确匹配，写入时自动补线 |
| multiple_candidates | 多个候选，核实是否需要经过 LoRA 等中间节点 |
| check_role | 条件端口或同类型多输入，按语义确定角色 |
| non_exact_type | 联合类型或通配符，需确认 |
| no_candidate | 检查上游节点及画布端口定义 |
| cycle_risk | 多条提议一起应用可能构成环路，暂不应用 |

返回的 `gaps` 描述原图。写入后看 `applied_count` 和 `remaining_count`，也可把结果交给 `review_workflow_result`，指定 `workflow="connections"`。如果已有校验错误或没有可补的连接，不会生成文件。部分补线允许保留草稿。后续用 `output_path` 和 `output_revision` 对新文件执行显式 `connect`，最后再进行严格校验。

工作流文件统一为 ComfyUI UI 0.4 JSON，可拖入画布修改。旧 API 工作流文件不再读取或写出。提交时在内存中生成 /prompt 所需的参数，同时附上 UI 画布元数据。修改画布后先导出或保存 JSON，再由 NodePilot 读取。当前没有实时同步。

### 分阶段搭建和统一填写种子

示例 [sdxl-draft.json](examples/sdxl-draft.json) 使用 animagine-xl-4.0-opt.safetensors。可以直接拖入 ComfyUI。七个节点已连接，种子待填。

- 调用 `apply_comfyui_workflow_patch` 时用 `create=true, draft=true` 创建草稿。节点 ID 使用十进制数字字符串。`add_node` 可省略 inputs，默认按网格放置，也可提供 `pos: [x, y]`。节点定义来自 object_info。自定义前端控件、动态输入、子图及旁路节点的执行可能需要在原生前端处理。
- 草稿允许缺少必填连接。省略 seed 或 noise_seed 时保留数值控件和生成后控制的位置，用 0 和 fixed 占位，并在节点 properties.nodepilot_pending_seeds 标记待填。明确传入整数 0 是有效种子。NodePilot 会拦截待填种子的提交，原生 ComfyUI 直接运行草稿则使用占位值 0。
- 最后用 `operations=[{"op":"set_seeds","seed":"random"}]` 生成一次随机数，统一填写所有待填种子，控制设为 fixed。亦可指定 0 至 9007199254740991 的整数。默认保留手动填写的非零值、已明确指定的种子和接线输入。加 `"scope":"all"` 可重设所有未接线种子。若要在占位值上明确指定 0，请通过 Patch 写入。
- 普通文件提交会为 KSampler、KSamplerAdvanced 和 RandomNoise 的 randomize 控件逐次抽取新种子。返回 seeds 按节点列出实际值，PNG 工作流同步记录，不修改源文件。fixed、increment、decrement 使用保存值，连续递增递减请用画布批量。实验和探测继续使用指定种子。若需大幅变化，先放开不必要的姿态、分区和构图限制，首轮采样决定主要布局。

```powershell
nodepilot workflow-patch --workflow examples/sdxl-draft.json --seed random --out ready.json
nodepilot workflow-validate --workflow ready.json
```

### MCP 工具

- `search_comfyui_nodes`：按用途搜索少量节点候选。
- `get_comfyui_node_schema`：按需获取一个节点的完整定义。
- `get_comfyui_workflow`：默认只返回节点清单；传入 `node_id` 才返回该节点参数和连接。
- `validate_comfyui_workflow` 检查节点、输入、参数、必填项、连接来源、输出索引、类型和环路。动态插件、模型兼容性及显存需求仍需实际运行确认。
- `apply_comfyui_workflow_patch` 整批校验后原子写入。只有显式接线操作可以直接替换连接。

Patch 操作结构：

```json
{
  "op": "set_parameters",
  "node_id": "3",
  "values": {"steps": 30, "cfg": 7.0, "sampler_name": "euler"}
}
```

默认输出到 `<原名>.edited.json`，已有文件必须显式设置 `overwrite=true` 才能覆盖。可将读取结果中的 `revision` 作为 `base_hash` 传入，防止修改已经变化的旧版本。校验失败时不写任何文件。

### CLI

```bash
# 精简节点清单；加 --node-id 3 查看该节点参数和连接
nodepilot workflow-summary --workflow workflow.json --node-id 3 --json

# 使用本地 Schema 校验
nodepilot workflow-validate --workflow workflow.json --object-info object-info.json --json

# 批量修改参数并另存
nodepilot workflow-patch --workflow workflow.json \
  --set 3.steps=30 --set 3.cfg=7.0 --set '3.sampler_name="euler"' \
  --out workflow-edited.json --object-info object-info.json --json
```

`--set` 的值优先按 JSON 解析，因此字符串可写成 `"euler"`，未加引号的普通文本也会按字符串处理。`--base-hash` 可传入原 revision；默认拒绝覆盖，显式加 `--overwrite` 才允许。

节点定义优先读取 `--object-info`；否则复用 `.nodepilot/object-info.json`，缓存不存在或指定 `--refresh-schema` 时从 `COMFYUI_URL`（默认 `http://127.0.0.1:8188`）的 `/object_info` 获取并缓存。完整 Schema 只落盘或按节点返回，不把整份目录交给模型。

## 两种状态

### 状态一：刷新快照

不带 `--cached` 时始终重新扫描：

```bash
nodepilot comfyui-info --root "E:\ComfyUI"
```

扫描 `custom_nodes`、`models/checkpoints`、`models/loras`，以及 `diffusion_models`、`unet`。成功后在当前工作目录生成：

```text
.nodepilot/
├─ comfyui-info.json       完整机器可读事实
└─ comfyui-info.md         完整人类可读文档
```

### 状态二：复用快照

```bash
nodepilot comfyui-info --cached --root "E:\ComfyUI"
```

优先读取已有 JSON，不扫描目录。以下情况自动回到状态一：

- 快照不存在、损坏或版本不兼容；
- `--root` 或 `COMFYUI_ROOT` 与快照根目录不一致。

复用结果会标记 `snapshot_state: reused`，刷新结果标记为 `refreshed`。复用时应向用户展示快照时间；用户要求“最新、实时、刷新”时不使用 `--cached`。

## 三种输出与调用时机

| 用户意图 | 模式 | 行为 |
| --- | --- | --- |
| 只确认目录可读取、环境是否完整 | `--summary` | 返回数量、警告、根目录和快照时间 |
| 要选模型、选插件或准备画图 | `--compact` | 一步返回分类清单，跳过摘要，不包含 summary 字段 |
| 明确要完整报告 | `--full` | 报告写入本地文件，屏幕只返回保存路径 |

### 分类清单与关键词筛选

```bash
# 直接获取分类清单
nodepilot comfyui-info --cached --root "E:\ComfyUI" --compact --json

# 只返回名字包含 flux 的插件和模型
nodepilot comfyui-info --cached --root "E:\ComfyUI" --compact --keyword flux --json

# 只返回名字包含 anime 的条目
nodepilot comfyui-info --cached --root "E:\ComfyUI" --compact --keyword anime --json
```

关键词匹配插件名称/显示名和模型文件名，不区分大小写。没有匹配项时返回空清单。`--keyword` 只能与 `--compact` 一起使用。

### 完整报告只落盘

```bash
nodepilot comfyui-info --cached --root "E:\ComfyUI" --full
```

屏幕只显示：

```text
完整报告已生成并保存在 <绝对路径>
```

完整内容位于 `.nodepilot/comfyui-info.json`，不会把报告正文输出给大模型。`--full --json` 也只返回包含 path 的简短状态 JSON。

### Agent 调用约定

1. **只确认环境通不通、东西全不全**：使用 `--summary --json`。
2. **明确要选模型、选插件或准备画图**：直接调用 `--compact --json`，不得先调用 summary。
3. **用户提供 flux、anime 等关键词**：在同一次 compact 调用中添加 `--keyword`，不要先取全量再过滤。
4. **用户要求完整报告**：使用 `--full`，只转述保存路径。
5. **用户要求最新、实时或刷新**：上述命令去掉 `--cached`；其余情况优先复用。

也支持 `python -m nodepilot comfyui-info ...`。整个流程不需要 ComfyUI 服务在线。

## Python 调用

```python
from nodepilot import collect_comfyui_info

report = collect_comfyui_info(root=r"E:\ComfyUI")
```

`collect_comfyui_info()` 只执行状态一的纯扫描并返回完整字典，不隐式读写缓存。`query_comfyui_info()` 提供可复用的缓存、状态选择和输出视图；CLI 负责打印，MCP 负责协议适配。

完整快照使用 `schema_version: 2`；摘要和 compact 是同一快照的精简视图，不修改快照文件。

## 项目结构

```text
src/nodepilot/
├─ main.py                 CLI 入口
├─ mcp_server.py           创建 FastMCP 实例并启动 stdio
├─ supervisor/             跨工作流审查、错误分类和修复建议
├─ tools/                  MCP 工具的参数、说明与注册
│  ├─ supervisor.py        审查结果并返回建议
│  ├─ __init__.py          register_tools 汇总注册
│  ├─ inventory.py         环境查询
│  ├─ editor.py            节点和工作流编辑
│  ├─ training.py          LoRA 训练
│  └─ execution.py         提交和查询任务
└─ workflow/               CLI 与 MCP 共用的业务逻辑
   ├─ __init__.py          WORKFLOWS 汇总 CLI 注册
   ├─ errors.py            编辑与执行共用的错误处理
   ├─ comfyui_info/        scan 扫描、snapshot 快照、query 查询
   ├─ connections/         node_connections 接线、断线和 UI 连线同步
   ├─ parameters/          node_parameters 设置节点参数、校验字段并保护已有连线
   ├─ workflow_editor/     registry 节点定义、document 图、validation 校验、
   │                       operations 操作类型、patch 修改、storage 文件读写
   ├─ lora_training/       templates 模板、jobs 任务、worker 后台进程
   └─ execution/           client HTTP 请求、jobs 提交与状态
```

每个工作流目录用 `__init__.py` 导出 Python 接口，用 `cli.py` 注册命令。新增工作流时在 `workflow/__init__.py` 的 `WORKFLOWS` 中登记。需要暴露给 MCP 时，在 `tools/` 下实现对应的 `register(mcp)`，再由 `tools/__init__.py` 调用。工具复用工作流函数，业务模块不依赖 MCP。

旧的 Python 导入路径 `nodepilot.features` 已改为 `nodepilot.workflow`。CLI 命令和 MCP 工具名保持不变。

## 从空文件路径创建工作流

调用 `apply_comfyui_workflow_patch` 时指定尚不存在的 workflow_path 和 create=true，将下列操作数组传入 operations。CLI 可将数组保存为 ops.json 后执行 `nodepilot workflow-patch --create --workflow preview.json --operations ops.json`。把 example.png 替换为 ComfyUI 输入目录中已存在的图片。

```json
[
  {"op":"add_node","node_id":"1","class_type":"LoadImage","inputs":{"image":"example.png"}},
  {"op":"add_node","node_id":"2","class_type":"PreviewImage","inputs":{}},
  {"op":"connect","node_id":"2","field":"images","source_id":"1","slot":0}
]
```

输出索引从 0 开始。也可在 inputs 中写入 ["1", 0]。断线用 {"op":"disconnect","node_id":"2","field":"images"}，删除用 {"op":"remove_node","node_id":"2"}。同一批操作结束时须补齐必填项并清理悬空连接。

## 通过 MCP 调用本地 sd-scripts 训练 LoRA

训练使用 COMFYUI_ROOT 的同级目录 Lora 和 sdscripts。未设置时按 D:/software/comfyui/ComfyUI 定位。固定 NodePilot 工作目录，以便跨会话读取 .nodepilot/lora-jobs 下的状态和日志。训练不需要启动 ComfyUI。

1. 调用 `list_lora_templates` 查看本地模板。支持 train_full_1500、train_test_50、train_test_50_512、train_test_50_768 和 train_test_50_fp8。实际步数以脚本参数为准。
2. 调用 `plan_lora_training` 预览命令。示例参数为 `{"template":"train_test_50_768","output_name":"wencheng_v2_test"}`。检查底模、TOML 数据集、分辨率和保存位置。输出名不带扩展名，已有同名权重或中间检查点时会拒绝启动。
3. 使用相同参数调用 `start_lora_training` 启动训练。NodePilot 读取本地 BAT 的训练参数，直接运行 sdscripts/venv/Scripts/accelerate.exe 和 sdxl_train_network.py，跳过交互式 pause。启动时重新读取模板，仅替换输出名。原模板中的磁盘缓存、输出目录和数据集设置继续生效。
4. 将 job_id 传给 `get_lora_job` 查询日志、退出码和权重路径。退出码为零且最终权重存在时标记 success。若强制终止后台进程，状态可能停留在 running。先确认训练进程已退出，再清理残留的 active.lock。
5. 训练完成后用 `get_comfyui_inventory` 传入 refresh=true 和权重名作为 keyword。推理仍通过 `submit_comfyui_workflow` 提交，用 `get_comfyui_job` 查询 prompt_id。

对应的 CLI 命令如下。

```powershell
nodepilot lora-templates
nodepilot lora-plan --template train_test_50_768 --output-name wencheng_v2_test
nodepilot lora-start --template train_test_50_768 --output-name wencheng_v2_test
nodepilot lora-job --job-id JOB_ID
```

### Supervisor 自动修复

通过 MCP 调用 `repair_comfyui_workflow`，传入 `workflow_path` 预览。确认后传入 `apply=true` 和预览的 `base_hash=revision`。也可以在命令行运行以下操作。

```powershell
$preview = nodepilot workflow-repair --workflow draft.json --json | ConvertFrom-Json
$preview.operations
nodepilot workflow-repair --workflow draft.json --apply --base-hash $preview.revision --seed 123
```

只补唯一且安全的连线和标记为待填的种子。显式设置的 0 保留。默认随机种子在保存时重新抽取。严格校验通过后另存为 `draft.repaired.json`，已有同名文件时可用 `--out` 更换路径。原文件保持不变。

`initial_errors` 和 `gaps` 描述原图，`errors` 描述本轮校验问题。仅 `status=saved` 表示已写入。遇到歧义会丢弃整批修改，调用方可根据 `review.findings` 选择 Agent，并结合原图和 `operations` 重新制定完整方案。每次申请修复最多尝试一轮，MCP 调用方可传回 `review.retry_count`，达到 3 次后停止自动修复。不会自动调用模型或提交生成任务。
遇到同类型的多个候选时，可用 MCP 工具 `plan_comfyui_repair` 请求宿主模型辅助选线。详见 [Agent 辅助补线](src/nodepilot/supervisor/README.md#agent-辅助补线)。
采样参数报错时，同一工具可根据 `goal`、项目预设和节点定义选择修复值。详见 [Agent 辅助采样参数修复](src/nodepilot/supervisor/README.md#agent-辅助采样参数修复)。

### 向现有画布插入 LoRA

MCP 工具 `insert_comfyui_lora` 接收 `workflow_path`、`source_id` 和 `lora_name`，可分别设置 `strength_model`、`strength_clip`。来源选择 CheckpointLoaderSimple 或 LoraLoader。全部直接使用该来源 MODEL 和 CLIP 的分支都会改接，VAE 保持原连接。先核对预览的 operations，再原样传入参数并追加 `apply=true`、`base_hash=预览返回的 revision`，默认另存为 `*.lora.json`。可用 `out_path` 指定新路径。仅剩待填种子时允许保存草稿，执行前需要补种子。节点定义可检查枚举值，不能保证权重与底模兼容。

### 向已有采样器插入 ControlNet

调用 `insert_comfyui_controlnet`，传入 `workflow_path`、`sampler_id`、`control_net_name`、ComfyUI 输入目录中的 `image` 文件名。默认 `preprocessor="openpose"`，也支持 `canny` 或用 `none` 直接读取已处理的控制图。请使用与预处理类型、底模匹配的权重。可设置 `strength`、`start_percent`、`end_percent`。

仅改接指定 KSampler 或 KSamplerAdvanced 的正负条件，保留上游条件链。先预览，再以相同参数追加 `apply=true` 和 `base_hash`（预览的 revision），默认另存为 `*.controlnet.json`。串联多个增强工具时，下一步使用上一步的 output_path。工具不会提交生图任务。

### 从自然语言规划 SDXL 工作流

MCP 调用 `plan_comfyui_workflow`，例如传入以下需求。将底模、LoRA 和参考图名称替换为本地资源名。

```json
{
  "goal": "森林里的人像，侧逆光，使用角色 LoRA 和参考图姿态，二次放大 1.5 倍",
  "checkpoint": "model.safetensors",
  "lora": "character.safetensors",
  "pose_image": "pose.png",
  "pose_model": "OpenPoseXL2.safetensors",
  "user_params": {"steps": 30}
}
```

未传 intent 时，工具通过 MCP Sampling 将 goal 发给宿主模型。请勿在 goal 中填写敏感信息。模型拆分主体、场景、动作和光照，选择 LoRA、OpenPose、局部背景、二次采样、亮度和锐化。Python 决定节点顺序、端口、布局和默认采样预设。显式 user_params 优先于模型建议。路径和权重名称由调用方提供。

- `client_required` 表示宿主不支持 Sampling。外层 Agent 根据返回的 intent_schema 填写 intent 并再次调用，跳过模型请求。
- `needs_input` 列出待补充素材或模型报告的未支持功能。再次调用时可复用返回的 intent。
- `blocked` 表示预检失败，检查 missing_nodes、errors 或 reason。
- `ready` 表示候选草稿通过静态预检。核对 nodes 和 sampling 后，将 arguments 加上新文件 workflow_path 传给 compose_sdxl_workflow。省略 seed 会保留待填种子。规划过程不会写画布或提交生图任务。静态预检无法保证权重兼容性。

命令行 `nodepilot workflow-plan` 接收结构化的 `--intent` JSON 与 `--checkpoint`，可通过 `--object-info` 指定本地节点定义。

### 自动匹配本地素材

调用 `plan_comfyui_workflow` 时设置 `auto_match=true`，或使用 CLI 的 `--auto-match`。默认关闭，已指定的文件名始终优先。外层 Agent 可以提供 `intent.asset_hints`，例如 `{"lora":"wencheng_v1"}`。使用 Sampling 时，模型从需求中提取明确提及的名称，本地候选清单不会随请求发送给模型。

规划器从加载节点的可选项中筛选 SDXL 底模、LoRA 和 OpenPose 权重。默认环境下会复用本地快照，读取能定位到的 LoRA Safetensors 文件头。指定外部 object_info_path 时只依据该文件的节点选项和文件名判断，避免混用不同安装目录的元数据。文件名推断仅供初筛，不能保证模型运行兼容。

检查 `asset_report.matches` 中的 selected、候选数量和前 8 个候选。名称相同或分数并列、架构未知、未找到匹配时需要进一步指定。姿态参考图要求文件名或不含扩展名的名称精确匹配，亦可直接提供 pose_image。自动选择结果只用于预检，核对后再调用搭建工具。

### 图片质量审查

使用 `inspect_comfyui_images` 批量检查本地成图。使用 `review_comfyui_image` 对照工作流预览参数修改建议。视觉模型需显式启用，默认不发送图片。详见[图片质量检测](src/nodepilot/workflow/image_quality/README.md)。

### 自动迭代与历史版本

MCP 工具 `optimize_comfyui_workflow` 面向已验证、已填种子的本地 UI 工作流。只运行可信画布。先用 `validate_comfyui_workflow` 获取 revision 和检查结果。以下为调用参数示例，路径和版本需替换。开启两项开关会实际消耗 GPU、写出图片，并将候选缩略图、目标和可调参数发送给宿主视觉模型。

```json
{
  "workflow_path": "portrait.json",
  "base_hash": "填入已核对的 revision",
  "run_dir": "runs/portrait-001",
  "output_dir": "D:/software/comfyui/ComfyUI/output",
  "goal": "保留柔和侧光，改善眼睛细节",
  "max_rounds": 3,
  "timeout_seconds": 300,
  "execute": true,
  "use_vision": true
}
```

- 默认不执行。需要支持多模态 Sampling 的宿主。默认不发送或改写提示词，允许时另设 `include_prompt=true`。每次使用全新 run_dir，output_dir 必须是当前 ComfyUI 的本地输出根目录。
- 每轮只提交一次。总上限为 1 至 5 轮，含初次出图。每轮归档 1 至 16 张 output 图片的 RGB PNG 副本，透明区域按白底合成。按本地提示数量选取最少的一张进入视觉审查，同分选第一张。多图工作流建议只用一个最终 SaveImage。
- 第二轮起同时审查当前候选和历史最佳，只有新候选胜出且调整方案通过校验才继续。打平、退步、重复参数、模型不确定、反馈无效或达到上限时停止。每轮保留独立的 UI 画布，原始文件和种子不变。最佳结果由 history.json 中的 best 指向，尚无明确判断时可为空。
- 查询进度可调用 `get_optimization_history(run_dir)` 或 `nodepilot optimization-history --run-dir runs/portrait-001`。历史可能含提示词、工作流、生成图片和本地路径，请妥善保管。timeout_seconds 是每轮排队和出图的轮询预算，单次网络请求可能额外耗时。超时或中断不会取消已排队的任务，也不会自动重提。可根据历史记录中的 prompt_id 查询任务状态。

### 本地 ComfyUI 实时画布

源码开发时，在 ComfyUI 原有启动命令末尾追加以下参数。配置使用相对路径，移动项目后只需调整启动参数中的 YAML 路径。请勿同时在 custom_nodes 中安装第二份扩展。

```powershell
--extra-model-paths-config "E:\university\NodePilot_master\NodePilot\nodepilot-bridge.yaml"
```
如果希望复制安装，可在 NodePilot 目录执行以下命令，替换为实际的 ComfyUI 根目录。安装命令只创建新的 custom_nodes/nodepilot_bridge 目录。已有同名扩展时会停止。

```powershell
.venv\Scripts\nodepilot.exe canvas --install-root "D:\software\comfyui\ComfyUI"
```

安装后重启 ComfyUI，刷新浏览器和 MCP 服务。使用 localhost 或 127.0.0.1 访问，默认服务地址为 http://127.0.0.1:8188，可通过 COMFYUI_URL 指定本机端口。桥接只适用于受信任的单用户本机环境，不要通过反向代理暴露。启用后本机其他进程也可能读取和修改画布。

1. 保持目标页面可见。调用 `get_comfyui_canvas`，可选 node_id 查看指定节点参数，或指定 out_path 另存快照。多个窗口同时可见时会选取最先响应的页面，请核对返回的节点清单。后续调用沿用 tab 标识。CLI 也支持 `nodepilot canvas --out snapshot.json`。
2. 调用 `patch_comfyui_canvas`，传入 tab、base_hash（读取结果的 revision）和 operations。支持工作流编辑器的参数、连线、增删节点和种子操作。默认仅预览，未完成草稿可显式设 draft=true。
3. 核对后原样传参并增加 apply=true。Python 备份当前 UI 0.4 JSON 至工作目录的 .nodepilot/canvas-backups，再向读取时的浏览器连接发送一次性写回请求。页面重新检查当前画布，遇到版本变化会拒绝。加载异常或回读不一致时尝试恢复。
4. applied 表示已更新浏览器内存，未触发出图或主动保存。遇到 verify_canvas 时先重新读取，必要时拖入 backup_path 恢复，避免直接重复操作。自定义控件、子图及特殊连线可能不兼容，建议先用普通工作流测试。

**可选的真实画布联调测试**

在独立测试环境打开可丢弃的空白画布，运行 `nodepilot canvas` 确认 node_count 为 0 并取得 tab。切换到项目目录，执行 `.venv\Scripts\python.exe tests/live_canvas.py --tab <标签页标识>`，将占位符替换为实际标识。脚本通过 MCP stdio 在该画布添加两个节点、连接 LATENT、写入固定种子并验证旧版本会被拒绝。它会保留测试草稿和备份，不会提交生图任务。常规单元测试不会运行此脚本。

### 提交前检查

`validate_comfyui_workflow` 和 `workflow-validate` 的 valid 表示图结构和参数校验结果，can_submit 表示是否通过本地提交检查。blockers 列出已确认的无输出、禁用或旁路节点、训练节点等阻塞项。warnings 提示未通向输出的分支、重复权重加载和空潜空间低降噪等情况，不会自动删除节点。节点定义缺少 output_node 时跳过可达性推断并给出提示。提交工具会再次校验。

### 查看和恢复画布历史

`list_comfyui_canvas_backups` 按新到旧列出当前工作目录的自动备份，支持 limit 和 offset。先用 get_comfyui_canvas 获取 tab、revision 和 workflow_id。选择同一工作流的 backup_id，调用 `restore_comfyui_canvas`，以当前 revision 作为 base_hash。预览 diff 后，追加返回的 backup_revision 和 apply=true 再调用。恢复前自动备份当前画布，返回的 backup_id 可用于撤销本次恢复。恢复不会提交生成任务。不同工作流 ID、已过期版本或无法解析的节点会阻止写入。仅恢复可信的本地备份。

### 运行错误审查

`submit_comfyui_workflow` 将 ComfyUI 返回的 HTTP 400 节点校验问题整理到 errors。若服务已接受任务，部分分支的问题列入 warnings。查询 `get_comfyui_job` 时使用 state 和 errors 判断失败节点，错误摘要取代了原始 messages。调用 `review_workflow_result` 并传入 workflow 为 execution，可获得模型资源、参数、连线或人工复核建议。异常文本可能含本地信息，分享前请核对。诊断本身不重新排队。
更多设计依据见[参考项目对比与优化路线](docs/参考项目对比与优化路线.md)。

### 工作流依赖清单

使用 `lock_comfyui_dependencies` 保存工作流旁的 `*.lock.json`。同名文件不会覆盖。可用 out_path 指定新文件，换机器后通过 `verify_comfyui_dependencies` 核对，非默认清单请传 lock_path。清单记录画布 revision、ComfyUI 版本、节点提供方及端口、可识别的权重和输入图相对名称。清单不保存提示词正文和本机安装路径。文件名仍可能含私人信息。

```powershell
nodepilot workflow-lock --workflow examples/sdxl-draft.json --hash-files
nodepilot workflow-verify --workflow examples/sdxl-draft.json
```

- 创建时默认只查名称和可获得的文件大小。使用 hash_files=true 可流式计算本地文件的 SHA-256，核对时沿用该模式。大文件会增加磁盘读取时间。校验不会加载模型到 GPU。
- 默认复用环境快照和节点缓存。插件更新后传 refresh=true，重新扫描目录和获取运行中的 ComfyUI 节点定义。使用外部 object_info_path 时仅凭此文件无法定位安装目录，需要同时传 root 才会读取该机器的文件和版本。
- 核对结果 match 表示已记录项目一致。changed 表示发现变化。incomplete 表示没有发现变化但存在无法核实的内容。动态连接、额外模型目录、未扫描到的插件版本和未计算的权重摘要都可能产生 unknown。
- 文件检查覆盖内置的常用底模、LoRA、ControlNet、VAE、UNET、CLIP、放大模型加载器和 LoadImage。第三方节点的自定义资源、插件源码及驱动环境不在检查范围内。画布移动节点也会改变 revision。清单用于检查复现条件，不会安装依赖或保证出图完全一致。

**可选的严格提交检查**

为已填种子的工作流创建带 hash_files=true 的清单，在 submit_comfyui_workflow 中传入 lock_path，或使用 `nodepilot workflow-submit --workflow ready.json --lock ready.lock.json`。提交前会重新扫描本地环境、刷新节点定义并核验依赖。若显式提供 object_info_path 则采用该文件，同时需要用 root 指定本地安装目录。发现变化或未核实项时不提交，并返回 dependencies 供 Agent 排查。快速清单未计算文件摘要，存在权重或输入图时无法通过严格检查。省略 lock_path 保留原有的提交方式。自动迭代工具不会隐式启用严格检查。

### 等待任务和查看进度

拿到 prompt_id 后可调用 `wait_comfyui_job`，默认等待 300 秒，可用 timeout_seconds 设置 1 至 3600 秒。命令行示例为 `nodepilot workflow-job --prompt-id <任务 UUID> --wait --timeout 300`，每条进度和最终结果各占一行 JSON。仅查询一次可继续使用 get_comfyui_job。

工具通过 WebSocket 接收当前节点和采样步数，只处理匹配 prompt_id 的消息。MCP 客户端需提供 progressToken 才能收到中途通知。通知计数表示收到的进度条数，消息中的步数属于当前节点。最终结果以 ComfyUI 历史为准。若服务端将事件定向到其他客户端，或连接不可用，仍通过队列及历史轮询。超时返回 timeout 和 last_state，不取消、不重新提交，网络请求可能额外占用时间。自动优化的每轮历史也会保存最近收到的 progress。

### 当前画布多轮生成

更新 nodepilot_bridge 后重启 ComfyUI、刷新前端并重启 MCP。工具依赖 features.yaml 中的 execution、canvas_bridge、batch_generation.enabled 和 batch_generation.canvas。关闭任一项可隐藏批量生成工具。无需开启视觉审核。

1. 保持目标页可见，用 get_comfyui_canvas 读取 tab 和 revision。
2. 调用 batch_generate_comfyui，传入 tab、base_hash（使用 revision）、batch_count=50、batch_size=2 和 seed_mode=randomize。默认只预览，预计请求 100 张。每轮一张可设 batch_size=1。
3. 核对预览后用相同参数加 execute=true。工具备份并修改当前画布，调用一次前端原生队列。入队期间请勿切换工作流或编辑参数。CLI 对应命令为 nodepilot canvas-batch，执行时加 --execute。

支持单个 EmptyLatentImage 或 EmptySD3LatentImage，批量大小和标准采样器种子须由节点自身控件提供。所有 KSampler 和 KSamplerAdvanced 使用相同的种子控制模式。待填种子在执行时随机初始化，后续由前端按 randomize、increment、decrement 或 fixed 更新。固定种子可能命中缓存或产生重复结果。

queued_rounds 表示前端确认入队的轮数。实际出图数以历史和保存节点为准。遇到 partial 或 unknown 先检查 ComfyUI 队列和历史，避免重复提交。恢复画布不会取消任务。

### 新建工作流的默认目录

使用 compose_sdxl_workflow 或 create=true 新建时，workflow_path 只填文件名（如 portrait.json），NodePilot 会保存到 ComfyUI 根目录下的 user/default/workflows。命令行同样使用 --workflow portrait.json。后续编辑使用返回的完整 output_path。同名文件会被拒绝。

自定义用户目录可通过 COMFYUI_WORKFLOWS_DIR 指定工作流文件夹。未设置时按 COMFYUI_ROOT 或自动发现的安装目录定位。显式指定目录的路径仍按原路径写入。

### 用自然语言指定单人姿态

用户只需描述动作，例如“全身站立，右手在脸旁比耶”。调用方 Agent 将描述转换为 intent.pose，调用 plan_comfyui_workflow，使用 auto_match=true 或指定兼容的 pose_model。支持 MCP sampling 的客户端也可只传目标与模型参数，由客户端模型填写姿态。缺少 sampling 时由调用方根据返回的 schema 填写坐标。

规划预览不会写入 PNG。把 ready 返回的 arguments 和新文件名传给 compose_sdxl_workflow，保存时自动绘制骨架并接入 LoadImage → ControlNetApplyAdvanced。姿态宽高同时决定初始潜空间尺寸。已有参考照片可单独传 pose_image，走 OpenposePreprocessor。

单独生成骨架可调用 generate_comfyui_pose，传 description 和 pose。也可运行 nodepilot pose-map --spec examples/jk-v-pose.json。默认写入 ComfyUI/input，可通过 COMFYUI_INPUT_DIR 指定实际输入目录。相同坐标复用同名文件。向已有图插入时使用返回的 pose_image 作为 image，设置 preprocessor=none。新文件在已打开的前端可能需要刷新才能出现在下拉列表中。

坐标原点在左上角，x 向右、y 向下，均为 0 到 1。body 依次为鼻、颈、右肩肘腕、左肩肘腕、右髋膝踝、左髋膝踝、右眼、左眼、右耳、左耳。左右以人物自身为准，隐藏点用 null。right_hand 和 left_hand 可选，各按拇指到小指顺序填写 20 个点，每指从指根到指尖 4 点。腕点取自 body。示例见 examples/jk-v-pose.json。坐标控制二维骨架，遮挡和手指细节仍取决于模型。

### 分段定位成图问题

使用 probe_comfyui_workflow 传入 workflow_path 和 node_ids（字符串数组）。默认只预览，execute=true 会裁去无关分支并在内存中给每个目标接入独立保存节点，一次提交。仅对信任的工作流执行。原文件保持不变。

以 jk-v-sign-v3.json 为例，选择 ["8","9","10","24","29"] 依次观察初次采样、潜空间放大、二次采样、局部重绘和最终融合。只选 ["10","29"] 可在同一轮中比较有无局部重绘。指定 seed（默认 42）统一替换上游 seed 和 noise_seed，batch_size 设为 1。遇到这些参数由连线控制时会拒绝执行。其他随机节点和自定义批量节点仍可能影响复现。

- LATENT 自动接 VAEDecode，save_latent=true 还会写 .latent。多套 VAE 时传 vae_id（提供 VAE 的节点编号）。IMAGE 直接保存。默认取第 0 个输出，可用 slots={"8":1} 指定其他端口。
- 用返回的 prompt_id 调用 wait_comfyui_job 或 get_comfyui_job，通过 stages 中的 image_id、latent_id 对应 outputs。文件位于 ComfyUI 输出目录的 NodePilot/probes 子目录。预览不预留最终目录，以执行结果为准。
- wait_comfyui_job 默认等待 300 秒，最长 3600 秒。客户端可能在 120 秒或其他时间提前结束前台等待。ComfyUI 继续运行，保留提交时的 prompt_id 并用 get_comfyui_job 续查，避免重复提交。
- CLI 示例为 nodepilot workflow-probe --workflow jk-v-sign-v3.json --node-ids 8 9 10 24 29 --save-latent，实际运行时追加 --execute。

inspect_comfyui_images 默认从文件名中的 pose、openpose、skeleton、mask 单词识别控制图。可显式指定 role 为 pose、mask、input 或 output。控制图只保留文件和尺寸告警。成片指标基于最长边不超过 1024 的灰度图，坐标以 analysis_size 为准。gradient_ratio_xy 为横向与纵向平均绝对梯度之比，纵向为零时返回 null。row_shift 给出相邻行水平错位候选，dx 为正代表下行向右偏移。结合最强行列边界、拉普拉斯方差和高通能量比较同尺寸阶段。纹理与构图也会影响这些值，valid 不能证明没有伪影。

### 编辑与环境清单

add_node 和 set_parameters 均可用 values 或 inputs，二选一。control_after_generate 放在该对象内，可选 fixed、randomize、increment、decrement。add_node 的 title 和 pos 放在操作顶层。修改已有节点可用 {"op":"set_title","node_id":"8","title":"基础采样"} 和 {"op":"move","node_id":"8","pos":[120,360]}。duplicate_workflow 接受 workflow_path 和 out_path，复制时分配新 ID 并拒绝覆盖。

get_comfyui_inventory 增加 controlnet、upscale_models、vae、embeddings。model_status 返回本地默认模型子目录的未过滤状态，available 表示有匹配格式的文件，empty 表示未扫描到模型，missing 表示目录缺失。额外映射的权重目录需结合加载节点的实时选项核对。

### 两阶段高清生成与局部修复

Animagine XL 4.0 Opt 默认采用 [同尺寸精修](docs/linework.md)。不指定尺寸或姿态时，默认双阶段使用 1152×1728。可用 width、height 和 refine_user_params 调整，或以 two_pass=false 单次生成。

双阶段工作流会分别保存首轮图和最终图，文件前缀为 `NodePilot/stage1` 和 `NodePilot/stage2`。首轮解码独立分支不回编码，第二轮继续使用潜空间。单阶段仍只保存一张。自动优化优先审核最终图。

其他底模可设置 intent.two_pass=true，直接调用 compose_sdxl_workflow 时传 two_pass=true。通用方案默认放大 1.25 倍，使用 nearest-exact，再按 baseline_refine 采样 20 步，CFG 5，降噪 0.35。可以通过 refine_scale、upscale_method 和 refine_user_params 调整。姿态控制用于第一阶段，第二阶段使用原始文本条件。未启用两阶段且没有指定放大时仍为单次采样。

examples/jk-v-sign-baseline.json 沿用 V3 的节点 8、9、10 和种子，节点 19 解码后直接保存。原始分辨率 832×1216，输出 1040×1520。需要将 examples/jk-v-pose.png 放入 ComfyUI/input。对照时保持两份工作流首轮和次轮的种子、批量大小一致，比较对应序号的图片。

先用 inspect_comfyui_images 检查成片。可选的 review_comfyui_image 在视觉模型给出 region 结论时返回局部修复参数，自动优化流程暂停并记录建议。关闭视觉审核时，外部 Agent 也可直接使用 compose_comfyui_region_repair。

1. 提供 image_path、checkpoint、prompt、box 和新文件名 workflow_path。box 以左上角为原点，顺序为左、上、右、下，均为 0 到 1 的比例。框内需留出过渡边缘。每边至少 64 像素。
2. 预览返回 crop（像素 x、y、宽、高）、sampling_size 和 image_hash。用相同参数加上 image_hash 和 apply=true，保存独立的 UI 工作流，并把选中的成片作为 PNG 副本放入 ComfyUI 输入目录。
3. 运行该工作流时，采样器只处理裁剪区域。默认降噪 0.35，边缘羽化 24 像素。最终图保存在 NodePilot/repairs 下。使用独立 SDXL checkpoint，不会自动重放原图 LoRA 或 ControlNet，透明输入会按白底合成。

命令行入口为 nodepilot workflow-region-repair。构建与提交分开，保存工作流不会触发生图。

## 从批量出图到实验对照

### 追踪任务

更新 nodepilot_bridge 后重启 ComfyUI、刷新页面并重启 MCP。batch_generate_comfyui 执行后返回 batch_id、queued_rounds 和 tracked_rounds。通过 list_comfyui_batches 找回本地记录，用 get_comfyui_batch_status 查询每轮的 prompt_id、种子、状态、耗时和 outputs。distinct_images 按子目录和文件名去重，缓存命中的图片也可能计入。update=false 只读本地记录。

记录位于启动目录下的 .nodepilot/batches。调用查询时同步服务端状态，桥接超时后会检查队列和最近 500 条历史中的批次标记。untracked 表示计划与已记录任务的差额，不能据此断定哪些轮次需要重跑。旧桥接未写入标记的任务无法追溯。cancel_comfyui_batch 仅删除指定批次排队中的任务，retry_failed_generations 仅从仍可查到的明确失败记录创建重试批次。两者默认预览，execute=true 生效。保持同一个 MCP 工作目录和 ComfyUI 实例。

### 六组对照实验

在项目根目录执行以下命令预览。实验使用当前节点定义，若加载节点缺少姿态图，请先刷新节点缓存。

    nodepilot experiment-comfyui-workflow --args-file examples/jk-v-experiment.json

experiment_comfyui_workflow 接受同一份 JSON。axes 的键为节点编号和参数名，最多 32 组。确认预览后传回 revision 作为 base_hash，并指定 execute=true。每组统一设置字面种子和单张批量，写入独立 SaveImage 前缀，保存可拖入画布的 JSON 副本。其他自定义节点可能有额外的随机性或写文件行为。遇到提交异常停止继续提交，已排队任务继续执行。

compare_comfyui_batch 需要 batch_id 和 ComfyUI 实际 output_dir，返回本地 HTML 和各图指标。HTML 直接引用原图，移动原图后链接会失效。按预览从 1 开始的编号调用 select_comfyui_variant，可将成功的实验版本另存到 out_path。实验副本保留固定种子、单张批量和实验输出前缀。remember_comfyui_experiment 通过 batch_id、index、note、verdict 记录 preferred、rejected 或 inconclusive，recall_comfyui_experience 可以按工作流或关键词查询。模型同名不保证版本一致。

### 自动分段诊断

1. diagnose_comfyui_stages 读取 workflow_path，多个保存节点时用 output_id 指定成片分支。核对 chain 和 unknown，传 base_hash 与 execute=true 后得到 diagnostic_id。固定种子默认 42。
2. read_comfyui_diagnosis 使用 diagnostic_id 和 output_dir 读取结果，按上游关系比较方向梯度比、逐行位移和高通能量。方向比变化超过 1.6 倍、错位占比增加超过 0.12 或能量降低过半会提示复核。缩放也会改变这些值。裁剪不直接比较，融合节点只与底图比较。自定义变换可手动用 probe_comfyui_workflow 补查。
3. plan_comfyui_diagnostic_repair 生成原参数和单项修改的实验。可指定 node_id、field 和 candidate。放大和细化节点内置 nearest-exact 与 0.35 候选。若已是该值或证据不足，交给 Agent 判断。对照实验执行、比较和选取沿用上一节流程，原文件始终保留。

### 其他工具

- plan_comfyui_resources 读取实时设备信息和相同工作流版本的批次历史。显存空闲低于 20% 或遇到 OOM 时建议单张多轮。没有匹配耗时样本时不提供估算。live=false 仅查本地。
- inspect_sdxl_compatibility 优先读取 safetensors 元数据，再参考文件名。自动扫描根目录的 extra_model_paths.yaml，多目录同名时无法确认具体文件。启动参数额外指定的其他配置文件不在扫描范围。
- layout_comfyui_workflow 预览按依赖层排列的节点与分组，apply=true 配合 base_hash 写入新副本。新建 SDXL 和局部修复工作流默认自动分组。
- extract_comfyui_subgraph 接收 node_ids，可选 include_upstream=true。指定 out_path 导出 UI 草稿，返回跨边界输入和输出。insert_comfyui_subgraph 用 bindings 将片段输入绑定到目标图上游，用 destinations 指定下游接收端。先预览，再传入 base_hash、fragment_hash 和 out_path。新节点重新编号，原目标节点不会自动删除。例如基线节点 9 可用 bindings={"9.samples":["8",0]} 和 destinations={"10.latent_image":["9",0]} 接回。插入时仅支持启用节点和可严格校验的成图。

以上结构化 CLI 命令将工具名中的下划线改为短横线，用 --args-file 传入参数对象。功能开关见 features.yaml。实验与诊断可独立于视觉模型使用。

## 运行时资源治理

[架构与预算设计](docs/runtime.md) · [多智能体任务分工](docs/runtime-tasks.md) · [配置](runtime.yaml) · [接入与验证](docs/runtime-results.md)

MCP 运行时默认关闭。可通过 observe 观察策略，再选择是否使用 enforce。CLI 保持原调用方式，工作流补丁提交始终校验版本并使用文件锁。


## 本机 LoRA 强度

参见 [LoRA 设置和对照记录](docs/lora-guide.md)。规划时同时提供 checkpoint 和 lora，未指定强度时省略两路参数，按 lora_guide 选档。用户明确设置优先。

## 自主设计画布

常规文生图仍可用 compose_sdxl_workflow。要组合多路条件、分支采样或后处理，可把 [雨夜车站的规划请求](examples/agent-graph.json) 作为 plan_comfyui_workflow 的参数。该示例将精修图分成原图和模糊层，滤色合成后保留首轮、精修和合成图。文件是 MCP 请求，规划器返回的保存操作才会生成可拖放的 UI JSON。

1. 按需查询本机节点和端口。提供 checkpoint 或用 auto_match 匹配底模。graph 与 intent 二选一，直接传 graph 时无需模型二次推理。
2. 在 graph.nodes 中给节点取别名，用 ["别名", 0] 引用输出端口。base 是底模，0、1、2 分别对应 MODEL、CLIP 和 VAE。节点排列顺序不限。默认补齐常规采样器和文本编码器的底模连接。使用 LoRA 时显式连接它的 MODEL 和 CLIP。
3. KSampler 可省略采样参数。首轮、同尺寸精修和放大重绘分别匹配预设。节点输入优先于默认值，F、H 的拦截仍生效。graph.seed 填充缺失的采样种子，留空时按草稿处理。
4. graph.outputs 按顺序列出要保存的别名，取第 0 个 IMAGE 或 LATENT 端口，后者自动解码。自动优化审核最后一项。其他端口或自定义路径可直接接 SaveImage。
5. 当 status 为 ready 时，调用返回的 tool，展开 arguments 并补充 workflow_path。默认一次保存并排版。已有坐标的手写补丁可省略 auto_layout。校验通过后仍需实跑确认显存及画面效果。
