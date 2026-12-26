# 按需组合 SDXL 工作流

这里仅保留 8 份可选参数示例。它们没有节点 ID、连线或完整画布，不能直接拖进 ComfyUI。Python 根据传入的字段搭建节点，最终生成的 UI JSON 才是可拖入画布的文件。MCP 调用可直接传用户自己的描述，无需读取这些示例。

## 先看两个组合

在 NodePilot 根目录运行以下命令。第一条只在主体图解码后加一个锐化节点，第二条增加场景、动作和光影，完全不需要姿态参考图。

```powershell
nodepilot workflow-compose --workflow workflows/portrait.json --part templates/subject/character.json --part templates/enhance/detail.json
nodepilot workflow-compose --workflow workflows/leap.json --part templates/subject/character.json --part templates/special/rooftops.json --part templates/special/leap.json --part templates/enhance/lighting.json --seed 42
```

| 分类 | 参数示例 | 组合效果 |
| --- | --- | --- |
| 主体 | [character](subject/character.json) | 提供底模、主体和负向提示词。可替换为人物、产品或风景 |
| 特殊场景 | [rooftops](special/rooftops.json) | 全局场景描述加区域条件，将远景提示限制到上方 45% |
| 特定动作 | [leap](special/leap.json) | 用文字引导跳跃动作，不能精确锁定姿势 |
| 参考姿态 | [openpose](special/openpose.json) | 用实际输入图片替换占位文件名。需 OpenposePreprocessor 和兼容的 ControlNet 权重 |
| 光影 | [lighting](enhance/lighting.json) | 光线方向由提示词引导，解码后轻调亮度。可分别使用这两个字段 |
| 细节 | [detail](enhance/detail.json) | 解码后锐化，不能修复面部结构 |
| 细化 | [refine](enhance/refine.json) | 潜空间放大并以 0.35 降噪二次采样，显存开销更高 |
| 主体特征 | [character_lora](enhance/character_lora.json) | 在提示词编码和采样前接入 LoRA，按需替换权重并补充触发词 |

各文件的字段合并后统一搭建，重复字段会报错。只创建新文件，不覆盖已有画布。省略种子时保留草稿标记，之后用 `workflow-patch --seed random` 统一回填。节点角色映射见返回值 `roles`。

## 采样参数与优先级

每次组合重新读取 [presets.yaml](../presets.yaml)。可通过 MCP 的 `presets_path` 或 CLI 的 `--presets-path` 指定文件。默认先找当前目录的同名文件，再找源码根目录或安装包附带的预设。指定文件缺失、格式错误或引用未知预设时停止构建。

| 生成场景 | 首轮预设 | 二轮预设 |
| --- | --- | --- |
| 普通文生图 | standard | 无 |
| OpenPose 控制 | guided | 无 |
| refine_scale 大于 1 | first_pass | refine |
| OpenPose 与二次采样同时启用 | guided | refine |

字段按用户指定值、Agent 建议、预设、节点默认值的顺序取值。仅允许覆盖 `sampling.overridable` 中的采样字段，最终结果还须通过本机节点 Schema 校验。种子仍通过独立的 seed 参数传递。首轮可用 `preset` 选择其他预设，或用 `agent_params` 和 `user_params` 局部调整。二轮独立使用 `refine_preset`、`refine_agent_params` 和 `refine_user_params`，不会继承首轮覆盖项。

例如在 `--part` 文件中添加以下字段，或将它们传给 MCP。首轮采用用户明确指定的 40 步和 Agent 建议的 CFG 5.5。二轮降噪按配置默认为 0.65，示例将其调回原来的 0.35。

```json
{
  "refine_scale": 1.25,
  "agent_params": {"steps": 30, "cfg": 5.5},
  "user_params": {"steps": 40},
  "refine_user_params": {"denoise": 0.35}
}
```

CLI 同样支持 `--preset`、`--refine-preset` 和四个参数对象选项，例如 `--user-params`。命令行同名字段覆盖参数文件中的同层字段。结果的 `sampling` 按采样阶段返回预设名、显式写入值和字段来源。来源为 `node_default` 的值由节点工厂补齐。

## MCP 调用

调用 `compose_sdxl_workflow` 时只需指定输出路径、底模和主体，再按目标选择字段。例如主体与光影组合：

```json
{
  "workflow_path": "workflows/product.json",
  "checkpoint": "animagine-xl-4.0-opt.safetensors",
  "subject": "a celadon teapot on a dark wooden table",
  "lighting": "soft window light from the right, gentle shadow",
  "detail": 0.2
}
```

主体描述不受示例限制。组装逻辑见 [builder.py](../src/nodepilot/workflow/composition/builder.py)。输出使用现有 Patch 校验和写入，不会自动提交生成任务。
