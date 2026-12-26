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

模块不持久化计数，不自动调用模型、写入工作流或重新启动任务。错误消息和日志仅作为诊断数据，传入前应移除敏感信息。
