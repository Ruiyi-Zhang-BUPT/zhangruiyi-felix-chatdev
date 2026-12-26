# zhangruiyi-felix-chatdev · ACPs-R 集成 spec

来源：`docs/project-charter.md`、`docs/grilling-decisions.md`、程序级
`docs/architecture/acps-refactored.md`；术语见本仓库 `GLOSSARY.md` 与程序根 `GLOSSARY.md`。

## Problem Statement

ChatDev 的多角色工作流能承接软件需求，但需求文本里的用户个人数据在进入编排前缺少统一的
同意、目的、分级、脱敏与审计门禁。需要在不改 ChatDev 上游的前提下，把「工作流运行」与
「模板目录」登记为 ACPs-R 能力，并对每次调用做默认拒绝、默认脱敏与可核验留痕。

## Solution

`chatdev_acps` 侧车适配层：
- 用共享 `ACPsGateway` 登记 A2A 工作流智能体（skill `chatdev.workflow.run`）与 MCP 工具
  `chatdev.workflow.list`；
- `ChatDevACPS.run_workflow(actor, task_prompt, consent_id, template=..., contact_phone=None)`
  组装 A2A Message；网关策略通过后掩码，再由 A2A stub handler 调 `ChatDevUpstream.run_workflow`；
- `list_workflows(actor, query, limit, consent_id)` 走 MCP 工具路径；`HttpChatDev` 实现
  `health()`、`list_workflows()` 与 `run_workflow()`（v0.1 live-smoke 仅用前两个）；
- demo / live-smoke CLI 与证据导出（report、ledger、trace、conformance cases、summary）。

## User Stories

1. 作为平台工程师，我要登记后发现 `chatdev.workflow.run`（a2a）与 `chatdev.workflow.list`（mcp）。
2. 作为开发者，我要带有效同意时提交工作流任务并拿到 stub 的 `final_message`。
3. 作为数据保护官，我要消息里的合成 `contact_phone` 在到达上游前变为 `138****8000`。
4. 作为数据保护官，我要无同意被拒（`CONSENT_MISSING`）且上游未被调用。
5. 作为数据保护官，我要未登记 actor 被拒（`ACTOR_NOT_ACTIVE`）、撤销同意被拒（`CONSENT_REVOKED`）。
6. 作为数据保护官，我要声明 `internal` 但同意级别不覆盖 internal 时被拒（`CONSENT_CLASS_MISMATCH`）。
7. 作为数据保护官，我要 MCP 模板列表请求的字段白名单 `query`/`limit` 生效（越界 → `FIELD_NOT_REGISTERED`）。
8. 作为审计员，我要允许与拒绝都有 `interaction.decision` 审计、哈希链 verify 通过、trace 可查。
9. 作为审计员，我要账本中不出现原始手机号。
10. 作为测试者，我要 conformance cases 可被独立 oracle 的 `check-trace` 验证。
11. 作为运维，我要 `live-smoke` 报告 `/healthz` 与 `/api/workflows` 的实测状态并标明未跑真实工作流。
12. 作为评审者，我要 demo 输出 `report.json`、`summary.md`、审计账本、`trace.json` 与 cases。
13. 作为平台工程师，我要同一条同意覆盖两个能力（capability_ids 列表）。
14. 作为安全评审者，我要拒绝路径不调用 `ChatDevUpstream.run_workflow` / `McpToolStub.call_tool`。

## Implementation Decisions

- 包 `chatdev_acps`：`upstream.py`、`adapter.py`、`cli.py`。
- 常量：agent AIC `1.2.156.3088.1.1.34C2.478BE0.3GF547.07QJ`；operator AIC
  `1.2.156.3088.1.1.34C2.478BDF.3GF600.1BZJ`；用途 `software-development`；
  capability id `chatdev.workflow.run` / `chatdev.workflow.list`。
- A2A card skill：`{"id":"chatdev.workflow.run","name":"ChatDev 工作流运行","description":...}`。
- MCP tool：`{"name":"chatdev.workflow.list","description":...,"inputSchema":{"type":"object","properties":{"query":{"type":"string"},"limit":{"type":"integer"}}}}`。
- Message 数据：`{"task_prompt": str, "template": str, "contact_phone": str|None}`；
  Message = `{"messageId": uuid4().hex, "role":"ROLE_USER","parts":[{"data": data}]}`。
- `ChatDevACPS(gateway, upstream)`；`run_workflow(...)` → `invoke_a2a_skill`；`list_workflows(...)`
  → `invoke_mcp_tool`；声明级别分别 `("sensitive_personal",)` 与 `("internal",)`（见核心 ticket 09）。
- `StubChatDev`：`health()` → `{"status":"ok","engine":"stub"}`；`list_workflows()` → 固定 3 个模板；
  `run_workflow(task_prompt, template, session_name)` → `{"status":"completed","final_message":"[stub] ...","engine":"stub","session_name":...}`；记录 calls。
- `HttpChatDev(base_url, timeout=10)`：`health()` GET `/healthz`（204/200 → ok）；`list_workflows()`
  GET `/api/workflows` 解析 `{"workflows":[...]}`；`run_workflow(...)` POST `/api/workflow/run`
  JSON `{"yaml_file": template, "task_prompt": ..., "session_name": ...}`，带 `Accept: application/json`。
  出错抛 `ChatDevUnavailable`（自定义异常）。
- 同意：`ConsentGrant(consent_id="consent-chatdev-001", subject="operator", grantee=OPERATOR_AIC,
  capability_ids=("chatdev.workflow.run","chatdev.workflow.list"), purposes=("software-development",),
  data_classes=(SENSITIVE_PERSONAL, INTERNAL), allow_raw=False, expires_at="2027-12-31T23:59:59Z")`。
- 固定 demo 时钟 `datetime(2026,12,26,12,0,tzinfo=timezone.utc)`。
- `cli demo --out DIR` 输出五件套：report.json、audit-ledger.jsonl、trace.json、conformance-cases.json、summary.md；
  `live-smoke --base-url http://127.0.0.1:8640 --out FILE` 记录 healthz 与 workflows count。

## Testing Decisions

- 公共接口：`ChatDevACPS.register()` / `run_workflow(...)` / `list_workflows(...)`、`StubChatDev`、`HttpChatDev.health`。
- 覆盖：能力发现；正向脱敏（stub 收到掩码电话）；无同意拒绝且 stub 未调用；未登记 actor；
  撤销同意；声明级别门槛；字段越界；审计 verify/trace；conformance 导出。
- 不测私有方法；不依赖外网；live 仅脚本。

## Out of Scope

- 真实 LLM 工作流验收、ChatDev 源码/镜像/Chart 修改、A2A HTTP/SSE、mTLS、CAI。
- ChatDev 精确实时事件流、人工输入、附件上传。

## Further Notes

- 上游 API 以本分支 2026-12-26 `live-smoke` 实测为准：`/healthz` 204、`/api/workflows` 200
  （42 个模板），见 `evidence/live-smoke.json` 与只读探针 `evidence/upstream-api-probe.txt`；
  基线部署审计不含 workflow 端点。`/api/workflow/run` 的 JSON 字段取自上游源码，未实测。
- 共享核心边界见 `../docs/architecture/acps-refactored.md` §8：v0.1 不扫描自由文本内嵌 PII；
  声明 sensitive 但无可识别模式的字段不保证替换（§8-12），见 README/cli `BOUNDARIES`。
- `--base-url` 只接受 `http(s)://host[:port][/path]`；含 userinfo/query/fragment 的 URL 被拒绝，
  不得进入报告、错误或日志（`base_url` 与 `health.base_url` 同样受此约束）。
- 账本 `ts` 取自网关时钟（`gateway.clock`），demo 固定为 `2026-12-26T12:00:00Z`，与
  report `fixed_now`/`generated_at`、cases `now`、summary 一致。
