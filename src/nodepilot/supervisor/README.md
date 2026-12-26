# 全局审查与修复调度

外部 Agent 调用 MCP 工具 `review_workflow_result`，把上一步的结构化结果放入 `result`。例如：

```json
{
  "workflow": "workflow_editor",
  "retry_count": 0,
  "result": {
    "valid": false,
    "errors": [{"node_id": "5", "field": "model", "code": "link_type", "message": "IMAGE 无法连接到 MODEL"}]
  }
}
```

`reviewer.py` 判断状态，`context.py` 统一错误字段，`classifier.py` 分类，`dispatcher.py` 选择建议处理角色，`recovery.py` 检查重试上限。

| 状态 | 调用方下一步 |
| --- | --- |
| passed | 当前检查通过，可继续下一阶段 |
| waiting | 查询原任务，避免重复提交 |
| needs_review | 查看 findings 中的节点、字段和 recovery 建议 |
| manual | 暂停修复并转交人工检查 |

示例中的连线错误交给 `connection_agent`。这些名称是外部 Agent 的角色标签。第一版由调用方显式发起审查、选择修复方案、调用已有 Workflow 并重新校验。每实际尝试一次修复，调用方将 retry_count 加一。达到 3 次仍有错误时建议人工处理。

审查工具本身只读，计数由调用方维护。传入日志前请移除敏感信息。

### Supervisor 自动修复

通过 MCP 调用 `repair_comfyui_workflow`，传入 `workflow_path` 预览。确认后传入 `apply=true` 和预览的 `base_hash=revision`。也可以在命令行运行以下操作。

```powershell
$preview = nodepilot workflow-repair --workflow draft.json --json | ConvertFrom-Json
$preview.operations
nodepilot workflow-repair --workflow draft.json --apply --base-hash $preview.revision --seed 123
```

只补唯一且安全的连线和标记为待填的种子。显式设置的 0 保留。默认随机种子在保存时重新抽取。严格校验通过后另存为 `draft.repaired.json`，已有同名文件时可用 `--out` 更换路径。原文件保持不变。

`initial_errors` 和 `gaps` 描述原图，`errors` 描述本轮校验问题。仅 `status=saved` 表示已写入。遇到歧义会丢弃整批修改，调用方可根据 `review.findings` 选择 Agent，并结合原图和 `operations` 重新制定完整方案。每次申请修复最多尝试一轮，MCP 调用方可传回 `review.retry_count`，达到 3 次后停止自动修复。不会自动调用模型或提交生成任务。

### Agent 辅助补线

调用 `plan_comfyui_repair(workflow_path, object_info_path=...)` 进行只读预览。仅当规则无法确定连线且存在类型完全匹配的候选时，才通过 MCP Sampling 向宿主请求选择。会发送候选节点标题、类型、端口和 ID。只有设置 `include_prompt=true` 时才附带每个候选 CLIPTextEncode 的前 300 个字符。标题本身可能包含敏感信息。

- `decision=proposed` 表示候选图已通过静态校验。核对语义后调用 `repair_comfyui_workflow`，沿用工作流和节点定义路径，传入 `choices=plan.choices`、`base_hash=plan.revision` 和 `apply=true`。保存时会重新检查候选来源和整张图。
- `client_required` 表示宿主不支持 Sampling，外层 Agent 可从 `options` 选取原样的 `choice` 对象组成数组，先用 `apply=false` 检查。
- `skipped` 表示无需或无法请求模型。`abstained`、`incomplete`、`rejected`、`sampling_failed`、`context_too_large` 需要检查候选或补充信息。预览不会保存或提交任务。

静态校验只确认结构和参数合法，无法判断正负提示词的语义是否正确。模型不能借此接口删除节点、替换已有连线或改写参数。

### Agent 辅助采样参数修复

`plan_comfyui_repair` 同时检查 KSampler 和 KSamplerAdvanced 已有的 steps、cfg、sampler_name、scheduler、denoise。只处理类型、枚举和上下限错误。有效值、连接、模型路径和提示词保持原样。待填种子仍由 Python 单独处理。

可传入 `goal="二次细化，优先使用 refine 预设"`。调用 Sampling 时宿主模型会收到 goal 和候选参数信息，请勿在 goal 中填写敏感内容。Python 将项目预设、节点默认值以及本地采样器和调度器列表按 Schema 过滤。返回的 `parameter_options` 中，`sources` 标明每个候选值的来源。

例如本地 steps 上限为 24 时，standard 的 25 会被排除。若候选中存在 24，模型可返回 `{"node_id":"3","field":"steps","value":24}`。与连线选择一起传入 `repair_comfyui_workflow` 的 choices，带上预览的 base_hash。未解决的错误会阻止整批保存。没有合法候选时需要手动处理。此功能不评价画质，也不会调整已经合法的参数。

### Agent 补建解码节点

当必填 IMAGE 端口没有可用来源、本地支持 VAEDecode 且已有可用的采样器 LATENT 和 VAE 输出时，`node_options` 会提供 `add_decode` 候选。模型只能选取已有的来源组合。Python 分配节点 ID 和画布位置，连接采样结果、VAE 与目标端口，整图验证后另存。模型无法指定任意节点类型或直接执行 Patch。

### 可选清理孤立节点

仅在明确需要清理时，调用 `plan_comfyui_repair` 并传入 `allow_remove=true` 和清理目标 `goal`。只有缺少必填端口、完全没有连线且处于启用状态的 VAEDecode、VAEEncode、ImageSharpen 才可能出现 `remove_isolated` 候选。核对节点 ID 后，在 `repair_comfyui_workflow` 中同时传入 `allow_remove=true`、选定的 `choices`、对应的 `base_hash` 和 `apply=true`。只修改另存的副本，保留原文件。结构校验通过不代表工作流一定能出图。
