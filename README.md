# zhangruiyi-felix-chatdev

[![CI](https://github.com/Ruiyi-Zhang-BUPT/zhangruiyi-felix-chatdev/actions/workflows/ci.yml/badge.svg)](https://github.com/Ruiyi-Zhang-BUPT/zhangruiyi-felix-chatdev/actions/workflows/ci.yml) [![CodeQL](https://github.com/Ruiyi-Zhang-BUPT/zhangruiyi-felix-chatdev/actions/workflows/codeql.yml/badge.svg)](https://github.com/Ruiyi-Zhang-BUPT/zhangruiyi-felix-chatdev/actions/workflows/codeql.yml) [![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

ChatDev × **ACPs-R v0.1** 的本地旁路适配项目（侧车）。不 fork、不改 ChatDev 上游：把
「ChatDev 工作流运行」（A2A skill `chatdev.workflow.run`）与「ChatDev 模板目录」（MCP
tool `chatdev.workflow.list`）登记到共享核心 `ACPsGateway`，由网关统一做同意、目的、
数据分级、默认脱敏与 SM3 哈希链审计；本仓库另提供确定性 demo 证据、一致性用例导出与
live-smoke 探测。

## 目的

ChatDev 的多角色工作流能承接软件需求，但需求文本里的用户联系方式等个人数据在进入编排前
缺少统一的同意、目的、分级、脱敏与留痕门禁。`chatdev_acps` 是挂在 ChatDev 前面的
**ACPs-R 侧车**：

- **默认拒绝**：未登记能力 / 未激活 actor / 无同意 / 撤销 / 过期 / 范围或级别不符 → 拒绝且不调用上游；
- **默认脱敏**：带同意的工作流请求声明 `sensitive_personal`，`contact_phone` 在到达上游前
  变为 `138****8000`，账本只写摘要与决定，不含原始载荷；
- **留痕可查**：允许与拒绝都写 `interaction.decision` 到 SM3 哈希链，`trace_id` 可回查；
- **独立复核**：demo 导出 `acps-r-conformance/v0.1` 用例与账本，交给独立 oracle
  `zhangruiyi-felix-testtools` 的 `check-trace` / `verify-ledger`。

文档入口：[立项书](docs/project-charter.md) · [设计自答](docs/grilling-decisions.md) ·
[集成 spec](.scratch/acps-integration/spec.md) · [tickets](.scratch/acps-integration/issues/) ·
[ADR 0001 侧车](docs/adr/0001-sidecar-adapter-over-gateway.md) ·
[ADR 0002 能力/级别](docs/adr/0002-workflow-capability-purpose-and-labels.md) ·
[ADR 0003 live 仅健康+目录](docs/adr/0003-live-health-and-list-only.md)。
共享核心在 `../acps-refactored`，程序总纲在 `../docs/program-charter.md`。

## 结构

```
src/chatdev_acps/
  upstream.py   ChatDev 上游边界：StubChatDev（降级桩）· HttpChatDev（/healthz、/api/workflows、/api/workflow/run）
  adapter.py    ChatDevACPS：登记 A2A skill 与 MCP tool；run_workflow / list_workflows 经网关
  cli.py        demo（证据五件套 + conformance cases）· live-smoke（health + 模板目录实测）
tests/          test_registration.py · test_workflow_flow.py · test_demo.py
scripts/verify.sh   pytest → demo → 独立 oracle check-trace → verify-ledger
evidence/       真实命令输出；evidence/demo/ 为 demo 五件套 + oracle 复核结果
```

| 能力 id | 绑定 | 用途 | 最高级别（声明） | 输入 |
| --- | --- | --- | --- | --- |
| `chatdev.workflow.run` | A2A | `software-development` | `sensitive_personal` | Message `parts[].data`：`task_prompt`、`template`、可选 `contact_phone` |
| `chatdev.workflow.list` | MCP | `software-development` | `internal` | `query`、`limit`（字段白名单） |

## 快速开始

在程序目录 `zhangruiyi-felix-acps-program/zhangruiyi-felix-chatdev`（主检出有 `.venv/`）：

```bash
.venv/bin/python -m pytest -q                       # 全量 pytest（pyproject 已设 pythonpath=src）
PYTHONPATH=src .venv/bin/python -m chatdev_acps.cli demo --out evidence/demo
PYTHONPATH=src .venv/bin/python -m chatdev_acps.cli live-smoke --out evidence/live-smoke.json
scripts/verify.sh                                    # 一键：pytest → demo → oracle 复核 → evidence/verify-output.txt
```

- 直接运行模块需要 `PYTHONPATH=src`（`verify.sh` 自动设置）；只跑 pytest 不需要。
- git worktree 没有自己的 `.venv/` 与同级 `zhangruiyi-felix-testtools/`：`scripts/verify.sh`
  用 `git rev-parse --git-common-dir` 找到主检出，复用主检出的 `.venv` 与
  `../zhangruiyi-felix-testtools`。也可用 `CHATDEV_PYTHON`、`ACPS_TESTTOOLS_DIR`、
  `ACPS_ORACLE_PYTHON` 显式覆盖。
- 测试不需要外网，也不访问真实 `127.0.0.1:8640`（live 用本地临时 HTTP server 或脚本）。

## CLI

入口 `chatdev_acps.cli:main(argv=None) -> int`；`python -m chatdev_acps.cli --help`。
退出码：`0` 成功；`1` 运行期错误（如 demo 不变量被破坏、报告写不出）；`2` 用法错误（argparse）。

### `demo --out DIR`（默认 `evidence/demo`）

固定时钟 `datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)`，合成数据，账本
`DIR/audit-ledger.jsonl`，`StubChatDev` 降级桩；`ChatDevACPS` 登记后
`gateway.register_actor(OPERATOR_AIC)`，并授予同意 `consent-chatdev-001`（覆盖两个能力、
用途 `software-development`、级别 `sensitive_personal`+`internal`、`allow_raw=False`、
有效期至 `2027-12-31T23:59:59Z`）。三条路径（固定 trace_id）：

| 路径 | trace_id | 调用 | 预期 |
| --- | --- | --- | --- |
| ① 工作流允许 | `demo-chatdev-run-allow` | `run_workflow(task_prompt="做一个合规检查工具", template="ChatDev_v1.yaml", contact_phone="13800138000", consent_id="consent-chatdev-001")` | allowed，手机号被掩码，stub 收到掩码值 |
| ② 无同意拒绝 | `demo-chatdev-run-deny` | 同一请求但 `consent_id=None` | denied，`CONSENT_MISSING`，不调用上游 |
| ③ 模板目录允许 | `demo-chatdev-list-allow` | `list_workflows(query="deep", limit=5, consent_id="consent-chatdev-001")` | allowed，返回匹配的 `workflows` |

输出（每次重跑先清理这五个文件，避免旧账本被追加）：

- `report.json` — schema `acps-r-chatdev-demo-report/v0.1`、`engine="stub"`、
  `counts`（`cases/allowed/denied/masked`）、`reason_codes`、`trace_ids`、
  `ledger_verify`（`[ok, count, first_bad_seq]`）、`boundaries` 及每条路径的
  决定 / 义务 / 生效级别 / 转发载荷 / 结果；
- `audit-ledger.jsonl` — 3 条 `interaction.decision` 的 SM3 哈希链；
- `trace.json` — 三个 trace_id 各自的账本事件；
- `conformance-cases.json` — `acps-r-conformance/v0.1`，3 条 case（`case_id` 即 trace_id）：
  `capability` 取自 `registry.get(...).capability`，`request.payload` 是 adapter 实际发出的
  原始 A2A Message（含账本记录的 `messageId`）/ MCP arguments，`declared_classes` 与
  adapter 调用一致（`sensitive_personal` / `internal`），`now=FIXED_NOW`，无同意的 case
  `consent=null`、`request.consent_id=null`；
- `summary.md` — 人读摘要（路径表、计数、证据文件、边界）。

### `live-smoke --out FILE [--base-url http://127.0.0.1:8640] [--timeout 10]`

用 `HttpChatDev(base_url, timeout)` 实测 `GET /healthz` 与 `GET /api/workflows`，只做健康检查
与模板目录，**不调用 `/api/workflow/run`、不跑真实工作流**。写
`acps-r-chatdev-live-smoke/v0.1`：

```json
{
  "schema": "acps-r-chatdev-live-smoke/v0.1",
  "at": "2026-12-26T03:43:47Z",
  "base_url": "http://127.0.0.1:8640",
  "reachable": true,
  "health": {"status": "ok", "http_status": 204, "base_url": "http://127.0.0.1:8640"},
  "workflows": {"count": 42, "sample": ["data_visualization_enhanced_v2.yaml", "..."]},
  "engine": "live-health-and-catalog",
  "note": "未验证真实 LLM 工作流"
}
```

- 可达且目录成功：`reachable=true`，`workflows={"count": n, "sample": [...前 3]}`；
- `ChatDevUnavailable`（连不上、超时、非预期状态码或响应形状）：如实写
  `reachable=false`、`health`/`workflows` 为 `null`（若 health 成功则保留 health）、
  `error` 文本（经 `_redact_error` 兜底脱敏 userinfo 与常见 token 参数，不含 token）；
- `--base-url` 只接受 `http(s)://host[:port][/path]`：含 userinfo（`user:pass@`）、query 或
  fragment 的 URL 在 `HttpChatDev` 构造时即被 `validate_base_url` 拒绝（退出码 1、不写报告、
  错误文本不回显 URL）；`base_url` 与 `health.base_url` 因此永不含凭据；
- 只要报告写出就返回 0；`workflows.count` / `sample` 是上游模板目录的实测快照，重跑可能变化。

## 证据（`evidence/`）

全部由真实命令产生并提交；本次结果由 ticket/04 worktree（与主检出同一提交）于 2026-12-26
跑出。证据内产物路径为仓库相对路径，`verify-output.txt` 的 `root` 指向主检出，不再包含
worktree 绝对路径。

| 文件 | 内容 / 本次结果 |
| --- | --- |
| `evidence/verify-output.txt` | `scripts/verify.sh` 的完整输出：pytest **65 passed**；demo；oracle check-trace **3/3 PASS**；oracle verify-ledger **ok=True count=3** |
| `evidence/demo/report.json` | `engine=stub`；counts `{cases:3, allowed:2, denied:1, masked:1}`；`reason_codes={"CONSENT_MISSING":1}`；`trace_ids` 三条；`ledger_verify=[true,3,null]`；8 条 `boundaries` |
| `evidence/demo/audit-ledger.jsonl` | 3 条 SM3 链记录（seq 1–3：allow / deny / allow），三条 `ts` 均为 `2026-12-26T12:00:00Z`，无原始手机号 |
| `evidence/demo/trace.json` | 三条 trace_id 各 1 条 `interaction.decision` 事件，`ts` 同为固定时钟 |
| `evidence/demo/conformance-cases.json` | 3 条 `acps-r-conformance/v0.1` 用例（allow / deny / list-allow） |
| `evidence/demo/summary.md` | demo 人读摘要（路径表 + 计数 + 边界） |
| `evidence/demo/oracle-check-trace.json` | `{"schema":"acps-oracle-check-trace/v0.1","cases":3,"passed":3,"mismatches":[]}` |
| `evidence/demo/oracle-verify-ledger.json` | `{"ok":true,"count":3,"first_bad_seq":null,...}`，`ledger` 为相对路径 `evidence/demo/audit-ledger.jsonl` |
| `evidence/live-smoke.json` | 实测 `127.0.0.1:8640`：`reachable=true`，`health=ok/204`，`workflows.count=42`，sample 3 条，`note=未验证真实 LLM 工作流` |
| `evidence/upstream-api-probe.txt` | 只读 curl 探针：`GET /healthz` → 204、`GET /api/workflows` → 200 且 count=42（无 POST、无敏感数据），作为「本分支 live-smoke 实测」的原始记录 |

复跑顺序（与 `scripts/verify.sh` 相同）：

```bash
PYTHONPATH=src .venv/bin/python -m pytest -o addopts= -q
PYTHONPATH=src .venv/bin/python -m chatdev_acps.cli demo --out evidence/demo
PYTHONPATH=../zhangruiyi-felix-testtools/src ../zhangruiyi-felix-testtools/.venv/bin/python -m acps_oracle.cli \
  check-trace evidence/demo/conformance-cases.json --out evidence/demo/oracle-check-trace.json
PYTHONPATH=../zhangruiyi-felix-testtools/src ../zhangruiyi-felix-testtools/.venv/bin/python -m acps_oracle.cli \
  verify-ledger evidence/demo/audit-ledger.jsonl --out evidence/demo/oracle-verify-ledger.json
PYTHONPATH=src .venv/bin/python -m chatdev_acps.cli live-smoke --out evidence/live-smoke.json
```

稳定性：demo 的计数、理由码、trace_id、`case_id`、决定与全部时间戳稳定：账本 / trace 的
`ts` 由网关 `gateway.clock` 固定为 `2026-12-26T12:00:00Z`，与 `report.json` 的
`generated_at`/`fixed_now`、`conformance-cases.json` 的 `now`、`summary.md` 一致。每次运行
A2A Message 的 `messageId` 仍会重新生成，因此账本 / trace / report / cases 中依赖
`messageId` 的字节与哈希随运行变化（账本、trace、report、cases 同步一致）。live 的 `at`、
workflow 数量与 sample 随上游实测变化。

## 边界（必须随结论一并引用）

- **合成数据**：demo 的任务文本、手机号与同意凭据均为合成；不含真实个人信息。
  `conformance-cases.json` 按核心约定保留合成原始请求快照（含合成手机号）供 oracle 复核，
  **其余证据文件（ledger / report / trace / summary / live-smoke）不含原始手机号**。
- **stub**：demo 的 `engine=stub`，使用 `StubChatDev` 进程内降级桩，未调用真实 LLM 或真实
  ChatDev 工作流；stub 结果不代表真实模型质量。
- **非生产**：demo 与 live-smoke 只是本地证据与联调，不代表生产部署或服务等级。
- **非合规认证**：测试 / oracle 通过不构成符合 393 号文的合规认证或法律意见；393 官方全文未取得。
- **账本边界**：本地 SM3 哈希链只写摘要/分级/决定；无法独自发现整链重写或末尾截断。
- **PII 扫描边界（同核心架构 §8-12）**：v0.1 只对整值精确匹配的叶子字段脱敏；`task_prompt`
  这类自由文本里内嵌的手机号、邮箱、身份证号**不会被扫描或改写**（见评审 W1）。
- **声明 sensitive 不保证替换（同核心架构 §8-12）**：本适配层无条件声明 `sensitive_personal`，
  但声明敏感而字段没有可识别模式时，核心 v0.1 会放行且不发生替换——`MASK` 义务与账本
  `masked=true` 不代表载荷已改写。生产启用前需要核心 fail-closed 或接入分类字典；
  不得据此宣称「需求文本里的个人数据已脱敏」。
- **未验证真实 LLM 工作流**：`live-smoke` 只实测 `/healthz` 与 `/api/workflows`；真实工作流
  run 未验收，模型网关可用性未探测（见 ADR 0003）。在补真实验收前不宣称
  「真实多智能体工作流已验收」。
- **不改上游 / 不改核心**：本仓库只修改侧车 `src/chatdev_acps/`、测试、脚本、证据与文档；
  ChatDev 上游与共享核心未改。

## 目录

```
docs/                 立项书 · 设计自答 · ADR · agents 指南
.scratch/acps-integration/   spec 与 tickets（Local Markdown tracker）
src/chatdev_acps/     upstream.py · adapter.py · cli.py
tests/                test_registration.py · test_workflow_flow.py · test_demo.py
scripts/verify.sh     复核脚本
evidence/             真实证据（demo 五件套 + oracle 结果 + live-smoke + upstream-api-probe + verify-output.txt）
```

## 许可与上游

本仓库原创代码以 **Apache License 2.0** 发布（见 `LICENSE`、`NOTICE`、`CHANGELOG.md`）。
本仓库是研究原型，不包含上游源码；涉及的上游项目及其许可证（仅作事实说明）：
DeerFlow（MIT）、ChatDev（Apache-2.0）、PilotDeck（AGPL-3.0-only）。若复用上游代码/素材，请遵守其相应许可证。

安全披露：见 `SECURITY.md`（使用 GitHub 私密漏洞报告）；贡献指南：`CONTRIBUTING.md`。
