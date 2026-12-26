# zhangruiyi-felix-chatdev 立项书

- 立项日期：2026-12-26（Asia/Shanghai）
- 项目名：`zhangruiyi-felix-chatdev`
- 上游基线：`repos/ChatDev` @ `464a681`（ChatDev 2.0 / DevAll）+ 企业补丁 `d557a89`；本地 Kubernetes
  namespace `chatdev`，入口 `http://127.0.0.1:8640`（另见 `chatdev-enterprise`）
- 计划类型：本地重构（旁路适配层），不 fork 上游、不改上游内核
- 工程方法：mattpocock/skills（setup → grill-with-docs → to-spec → to-tickets → implement-spec/TDD → code-review）

## 1. 为什么做

ChatDev 的强项是把软件需求拆给 CEO/CTO/程序员/测试等多个角色协同完成；但一条业务需求进入多角色
编排前，可能夹带用户联系方式等个人数据，现有 ChatDev API 没有「同意、目的、分级、脱敏、全程留痕」
的统一门禁。393 号文公开二手解读要求权限最小化、应隐尽隐、操作留痕与可溯源；本项目把工作流运行
入口放到 **ACPs 合规网关** 之后，并为模板发现提供只读 MCP 工具。

## 2. 目标（v0.1）

1. 把 ChatDev 工作流运行登记为 ACPs-R 能力：
   - A2A 技能 `chatdev.workflow.run`（ChatDev 工作流智能体，参数/模板/合成联系方式）；
   - MCP 工具 `chatdev.workflow.list`（模板目录，字段 `query`/`limit`）。
2. `chatdev_acps` 作为侧车适配层使用共享 `ACPsGateway`：有同意时工作流任务照常执行（stub 或
   live list），合成手机号在进入上游前默认脱敏；无同意/未登记/撤销/级别不符被拒且不调用上游。
3. 每次允许/拒绝写 `interaction.decision` 到 SM3 哈希链；导出 conformance cases 给独立 oracle。
4. 产出可复跑 demo 证据；live-smoke 实测 `/healthz` 与 `/api/workflows`（本分支 2026-12-26
   实测 204 / 200，见 `evidence/live-smoke.json` 与 `evidence/upstream-api-probe.txt`）。

## 3. 能力与数据契约

| 能力 id | 绑定 | 用途 | 最高级别 | 原值 | 输入字段 |
|---|---|---|---|---|---|
| `chatdev.workflow.run` | A2A | `software-development` | `sensitive_personal` | 否（默认 MASK） | 消息 `parts[].data` 含 `task_prompt`、`template`、可选 `contact_phone` |
| `chatdev.workflow.list` | MCP | `software-development` | `internal` | 否 | `query`, `limit` |

- 智能体 AIC：`1.2.156.3088.1.1.34C2.478BE0.3GF547.07QJ`（demo）；操作者 AIC：
  `1.2.156.3088.1.1.34C2.478BDF.3GF600.1BZJ`；ARSP salt `0x1234`。
- 同意：`ConsentGrant(consent_id="consent-chatdev-001", ...)`，覆盖两个能力、用途
  `software-development`、`data_classes=("sensitive_personal","internal")`、`allow_raw=False`。
- 上游接口（`HttpChatDev`）：`GET /healthz`（204）、`GET /api/workflows`（JSON `workflows: []`）
  由本分支 live-smoke 实测（见 `evidence/upstream-api-probe.txt`）；`POST /api/workflow/run`
  （JSON；`yaml_file`、`task_prompt`、`session_name`）字段取自上游源码、未实测。v0.1 live-smoke
  只用前两个 GET；不在验收中跑真实 LLM 工作流。

## 4. 不在范围

- 不修改 ChatDev 上游源码或已部署镜像/Chart（企业补丁保持原样）。
- 不跑真实 LLM 工作流作验收（未验证真实 LLM 工作流，模型网关可用性未探测；见 ADR 0003）；
  `StubChatDev` 用于确定性路径。
- 不实现 A2A HTTP/SSE、mTLS、CAI、持久化注册中心。
- 不将测试通过表述为符合 393 号文评测。

## 5. 安全控制（局部已实现）

- 默认拒绝（能力/身份/同意 × 目的 × 级别 × 字段）。
- 应隐尽隐：`contact_phone` 检测为 `sensitive_personal` → MASK；上游收到掩码值，账本不含原值。
- 留痕与溯源：允许/拒绝均有 `interaction.decision`，SM3 哈希链可 verify，trace_id 可查。
- 数据分级：`DataClass` 四级；MCP 模板目录声明 `internal`；`declared_classes` 经 gateway 扩展传入。

## 6. 验收标准

- AC-CD-1：pytest 全绿，覆盖能力登记/发现、正向脱敏、无同意拒绝、未登记 actor、撤销同意、声明级别门槛。
- AC-CD-2：`python -m chatdev_acps.cli demo --out evidence/demo` 产出五件套：report.json、
  audit-ledger.jsonl、trace.json、conformance-cases.json、summary.md；ledger verify 通过，
  账本 `ts` 与报告 `fixed_now` 同为 `2026-12-26T12:00:00Z`。
- AC-CD-3：独立 oracle `check-trace` / `verify-ledger` 对本案证据通过。
- AC-CD-4：live-smoke 记录 `/healthz` 与 `/api/workflows` 实测结果，并写清未跑真实工作流。
- AC-CD-5：两轴代码评审报告存在，fix 后复审通过。

## 7. 团队与任务

- lead：总纲、集成、验收、最终交付。
- chatdev 实现子智能体：按 `.scratch/acps-integration/issues/` 的 tickets 在独立 worktree 实现。
- 评审子智能体：Standards / Spec 两轴评审。
- Timeline：`tree-cad038b4b14e3e38` 的 `chatdev` 组（`cd-setup`…`cd-verify`）。
