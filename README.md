# NodePilot

轻量本地 ComfyUI 环境查询工具。只扫描文件，不连接、不启动 ComfyUI；使用“刷新快照 / 复用快照”两种状态减少重复扫描和 Agent token。支持直接执行 CLI，也支持作为 MCP 工具提供给 Agent。

## 安装

要求 Python 3.11+。CLI 查询使用标准库；MCP 接入使用官方 Python MCP SDK。

```bash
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

## 最简通用框架

```text
src/nodepilot/
├─ main.py                 通用 CLI 入口
├─ mcp_server.py           MCP 协议适配层
├─ __main__.py
├─ __init__.py
└─ features/
   ├─ __init__.py          显式功能注册表
   └─ comfyui_info.py      当前功能与可复用查询函数
```

未来工作流搭建、参数优化、LoRA 训练分别新增 `features/workflow_builder.py`、`parameter_optimizer.py`、`lora_train.py`，提供可复用 Python 函数和 `register(subparsers)`，再加入 `FEATURES`。主入口不变；只有真实复用出现时才提取公共模块。

当前仅实现环境查询，其他功能尚未实现。
