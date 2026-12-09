# NodePilot 本地信息工具

一个轻量、只读的 ComfyUI 本地信息采集脚本。当前不涉及 MCP，不安装或修改 ComfyUI，只负责回答：

- `custom_nodes` 中有哪些插件，是否启用，版本是什么；
- `models` 中有哪些底模和 LoRA，实际路径和文件大小是什么；
- 当前运行中的 ComfyUI 实际加载了哪些节点。

脚本仅使用 Python 标准库，要求 Python 3.11+，无需 `pip install`。

## 快速使用

在 NodePilot 目录运行，把路径替换成你的 ComfyUI 根目录：

```bash
python comfyui_info.py --root "E:\ComfyUI"
```

ComfyUI 根目录应当包含 `main.py`、`custom_nodes` 和 `models`。例如便携版通常使用：

```bash
python comfyui_info.py --root "E:\ComfyUI_windows_portable\ComfyUI"
```

也支持模块方式运行：

```bash
python -m nodepilot_tools --root "E:\ComfyUI"
```

### 输出 JSON

```bash
python comfyui_info.py --root "E:\ComfyUI" --json
```

保存完整报告：

```bash
python comfyui_info.py --root "E:\ComfyUI" --output "comfyui-info.json"
```

`--output` 始终写入 JSON；不加 `--json` 时，终端仍显示便于阅读的中文清单。

### 只扫描本地文件

```bash
python comfyui_info.py --root "E:\ComfyUI" --offline
```

离线模式会读取插件和模型，但不会连接 ComfyUI，因此无法获得真实已加载节点。此时节点数量显示为“未知”，不会误报为 0。

### 指定 ComfyUI 服务

默认访问 `http://127.0.0.1:8188`。如果使用其他端口：

```bash
python comfyui_info.py --root "E:\ComfyUI" --url "http://127.0.0.1:8189"
```

节点查询依次尝试：

1. `/api/object_info`
2. `/object_info`

节点数据来自正在运行的 ComfyUI，而不是静态猜测 Python 源码，因此包含内置节点和已成功加载的自定义节点。

## 目录自动发现

未传 `--root` 时，按以下顺序处理：

1. `COMFYUI_ROOT` 环境变量；
2. 当前目录；
3. NodePilot 同级或下级常见 `ComfyUI` 目录；
4. 用户目录及 Windows 常见盘符下的 `ComfyUI` 和便携版目录。

推荐自动化调用时显式传入 `--root`，避免目标不明确。

```bash
set COMFYUI_ROOT=E:\ComfyUI
python comfyui_info.py
```

在 Git Bash 中可这样设置：

```bash
export COMFYUI_ROOT="E:/ComfyUI"
python comfyui_info.py
```

服务地址也可通过 `COMFYUI_URL` 环境变量配置。

## Python 调用

```python
from nodepilot_tools import collect_comfyui_info

report = collect_comfyui_info(root=r"E:\ComfyUI")

for plugin in report["plugins"]:
    print(plugin["name"], plugin["enabled"], plugin["version"])

for model in report["models"]["base_models"]:
    print(model["relative_path"], model["size_bytes"])

for lora in report["models"]["loras"]:
    print(lora["relative_path"])

if report["nodes"]["available"]:
    for node in report["nodes"]["items"]:
        print(node["category"], node["name"], node["python_module"])
```

也可以分别调用底层函数：

```python
from nodepilot_tools.comfyui_info import (
    fetch_loaded_nodes,
    find_comfyui_root,
    scan_models,
    scan_plugins,
)
```

所有文件扫描和 HTTP 查询都是只读操作。

## 报告结构

```json
{
  "schema_version": 1,
  "generated_at": "UTC 时间",
  "comfyui_root": "E:\\ComfyUI",
  "root_source": "argument",
  "server": {
    "base_url": "http://127.0.0.1:8188",
    "reachable": true,
    "object_info_endpoint": "http://127.0.0.1:8188/api/object_info",
    "error": null
  },
  "plugins": [],
  "models": {
    "base_models": [],
    "loras": []
  },
  "nodes": {
    "available": true,
    "source": "comfyui_api",
    "total": 0,
    "items": []
  },
  "summary": {
    "plugins": 0,
    "enabled_plugins": 0,
    "base_models": 0,
    "loras": 0,
    "loaded_nodes": 0
  },
  "warnings": []
}
```

字段约定：

- 插件包括目录插件、单文件 `.py` 插件以及 `.disabled` 禁用项；
- 插件版本和显示名从有效的 `pyproject.toml` 读取，没有元数据时为 `null`；
- 底模扫描 `checkpoints`、`diffusion_models` 和 `unet`；
- LoRA 扫描 `loras`；
- 模型扫描递归包含子目录，支持 `.safetensors`、`.ckpt`、`.pt`、`.pth`、`.bin` 和 `.gguf`；
- 每个模型包含 `category`、`relative_path`、绝对 `path` 和 `size_bytes`；
- 节点接口不可用或离线时，`nodes.available=false`、`nodes.total=null`；
- 非致命问题放入 `warnings`，不会把部分采集失败伪装成空清单。

## 命令参数

```text
--root PATH       ComfyUI 根目录
--url URL         ComfyUI 服务地址，默认 http://127.0.0.1:8188
--timeout SECONDS API 超时时间，默认 2 秒
--offline         不请求节点 API
--json            终端输出完整 JSON
--output PATH     将完整 JSON 保存到文件
```

退出码：

- `0`：获得了本地文件信息或节点信息；
- `1`：既未找到 ComfyUI 目录，也未获得节点信息；
- `2`：参数、目录、URL 或输出文件存在明确错误。

## 当前边界

- 节点清单需要 ComfyUI 正在运行；脚本不会替你启动服务；
- 加载失败的插件仍可能出现在文件系统插件列表，但不会出现在已加载节点中，两者语义不同；
- 当前扫描 ComfyUI 根目录下的 `models`，尚未解析 `extra_model_paths.yaml` 中的外部模型目录；
- 当前不读取 Civitai、Hugging Face 或 ModelScope，不获取云端模型信息；
- 当前不修改插件、不安装依赖、不运行工作流。

## 文件结构

```text
comfyui_info.py                 # 直接运行入口
nodepilot_tools/
├─ __init__.py                 # 对外导出 collect_comfyui_info
├─ __main__.py                 # python -m nodepilot_tools
└─ comfyui_info.py             # 扫描、API、JSON 和 CLI 实现
```

## 验证情况

已完成：

- Python 编译检查；
- 直接脚本和模块入口检查；
- Windows UTF-8 中文输出检查；
- 临时 ComfyUI 目录的插件、底模、LoRA 扫描；
- 禁用插件、嵌套模型目录和非模型文件过滤；
- 本地真实 HTTP 请求的节点采集及接口 404 回退；
- JSON 标准输出与文件输出的一致性；
- 当前机器缺少 ComfyUI 时的错误与“节点未知”状态。

当前开发机未在 `E:\university` 找到 ComfyUI 主程序，`127.0.0.1:8188` 也未运行，因此尚未对真实 ComfyUI 部署执行最终清单核对。使用上面的 `--root` 命令即可在你的部署上运行。
