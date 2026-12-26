# ChatDev × ACPs-R demo 摘要

- 生成时间（固定时钟）：`2026-12-26T12:00:00Z`
- 报告 schema：`acps-r-chatdev-demo-report/v0.1` · 引擎：`stub`（StubChatDev 进程内降级桩）
- 操作者：`1.2.156.3088.1.1.34C2.478BDF.3GF600.1BZJ` · 智能体：`1.2.156.3088.1.1.34C2.478BE0.3GF547.07QJ`

## 三条路径

| 路径 | trace_id | 绑定 | 能力 | 决定 | 理由码 | 义务 | 转发载荷 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| run-workflow-allow | `demo-chatdev-run-allow` | a2a | `chatdev.workflow.run` | allow | — | AUDIT, RETENTION, MASK | 已脱敏（contact_phone → 138****8000） |
| run-workflow-deny | `demo-chatdev-run-deny` | a2a | `chatdev.workflow.run` | deny | CONSENT_MISSING | — | 不转发（下游未调用） |
| list-workflows-allow | `demo-chatdev-list-allow` | mcp | `chatdev.workflow.list` | allow | — | AUDIT, RETENTION | 原样转发（字段白名单内） |

## 计数与核验

- 用例 3 条：允许 2，拒绝 1，脱敏 1 次。
- 理由码：CONSENT_MISSING ×1。
- 审计账本：3 条记录，verify=true（first_bad_seq=None）。
- 一致性用例：`conformance-cases.json`（3 条，schema `acps-r-conformance/v0.1`），供独立 oracle 的 `check-trace` 复核。

## 证据文件

- `report.json` — 机器可读的计数、理由码、ledger_verify、路径决定与边界。
- `audit-ledger.jsonl` — SM3 哈希链账本（只含摘要/分级/决定）。
- `trace.json` — 三条 trace_id 各自的账本事件。
- `conformance-cases.json` — 一致性用例（原始请求快照 + observed；含合成手机号）。
- `summary.md` — 本摘要。

## 边界

- 合成数据：任务文本、手机号与同意凭据均为演示用合成数据，不含真实个人信息；conformance-cases.json 按核心约定保留合成原始请求快照供独立 oracle 复核，其余证据文件不含原始手机号。
- stub：engine=stub，ChatDev 上游为进程内 StubChatDev 降级桩，返回固定结果，未调用真实 LLM 或真实 ChatDev 工作流。
- 非生产：本 demo 仅用于本地证据与联调，不代表生产部署、生产可用性或服务等级。
- 非合规认证：不构成 393 号文合规认证、测评通过或法律意见。
- 未验证真实 LLM 工作流：live-smoke 只实测 /healthz 与 /api/workflows，未运行真实工作流，也未探测模型网关是否可用。
- 账本是本地 SM3 哈希链，只写摘要、分级与决定，不含原始载荷；无法独自发现整链重写或末尾截断。
- PII 扫描边界（核心架构 §8-12）：v0.1 只对整值精确匹配的叶子字段脱敏；task_prompt 等自由文本里内嵌的手机号、邮箱、身份证号不会被扫描或改写。
- 声明 sensitive 的字段若没有可识别模式，不保证被替换：本适配层无条件声明 sensitive_personal，MASK 义务成立不代表载荷已改写；生产启用前需要核心 fail-closed 或接入分类字典。

复跑：`.venv/bin/python -m chatdev_acps.cli demo --out evidence/demo`；`scripts/verify.sh` 串起 pytest、demo 与独立 oracle 的 `check-trace` / `verify-ledger`。
