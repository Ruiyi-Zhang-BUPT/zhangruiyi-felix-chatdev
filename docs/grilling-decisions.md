# 设计树自答（grill-with-docs，lead 代决）

用户已授权「除非 skill 建议问我，其他所有都授权给你」。事实来自标准研究、协议映射与基线审计三份文档。

| # | 问题 | 决定 |
|---|---|---|
| Q1 | 接在哪一层？ | 独立侧车适配层 + 共享 ACPs 网关；不改 ChatDev 内核（ADR-0001）。 |
| Q2 | 对外暴露什么？ | A2A `chatdev.workflow.run`；MCP `chatdev.workflow.list`（ADR-0002）。 |
| Q3 | 敏感数据怎么演示？ | 合成手机号 `13800138000` 放进 `parts[].data.contact_phone`，默认脱敏。 |
| Q4 | 真实工作流能跑吗？ | 模型网关不可用 → `StubChatDev`，`engine=stub`；live 只验健康与模板列表（ADR-0003）。 |
| Q5 | 同意范围？ | 一条同意覆盖两个能力，data_classes 含 sensitive_personal 与 internal，`allow_raw=False`。 |
| Q6 | 与 oracle 如何对齐？ | 共享 `conformance` 导出 cases；`check-trace` / `verify-ledger` 联跑。 |
