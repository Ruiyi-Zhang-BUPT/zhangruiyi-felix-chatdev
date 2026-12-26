# 03: demo 证据、conformance cases 与 live smoke

**What to build:** `python -m chatdev_acps.cli demo --out DIR` 用固定时钟与合成数据跑通
「允许（脱敏）工作流」「无同意拒绝」「模板目录允许」三条路径并产出 report/ledger/cases/summary；
`live-smoke` 访问 `/healthz` 与 `/api/workflows` 记录实测；`scripts/verify.sh` 串起 pytest、demo
与独立 oracle 的 `check-trace`/`verify-ledger`。

**Blocked by:** 02

**Status:** done

- [x] demo 输出五件套（report.json / audit-ledger.jsonl / trace.json / conformance-cases.json / summary.md），计数稳定，engine=stub
- [x] conformance cases 字段对齐 oracle schema 且可 JSON 序列化
- [x] live-smoke 记录 healthz 状态与 workflows 数量并标明未跑真实工作流
- [x] README/边界/复跑命令就位；`scripts/verify.sh` 可复跑
- [x] pytest 仍全绿

## Comments

- 2026-12-26 lead: 已合并；52 passed；check-trace 3/3；verify-ledger OK；live-smoke healthz 204 + workflows 42（live-health-and-catalog）。
