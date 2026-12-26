# 工作流能力、用途与数据分级的约定

登记两个能力：A2A `chatdev.workflow.run`（用途 `software-development`，最高
`sensitive_personal`，默认 `allow_raw_sensitive=false`）与 MCP `chatdev.workflow.list`
（用途 `software-development`，最高 `internal`，允许字段 `query`/`limit`）。
工作流消息的 `parts[].data.contact_phone` 按 `sensitive_personal` 检测并默认脱敏。

## 后果

- 同意必须覆盖被调用能力的 id、用途与有效级别；`declared_classes` 经 gateway 扩展传入。
- 合成测试号码不作为真实用户信息；正文内嵌 PII 不在 v0.1 检测范围。
