# 02: 工作流任务与模板目录经网关的策略/脱敏/审计端到端

**What to build:** `ChatDevACPS.run_workflow(...)` 与 `list_workflows(...)` 经网关：
有同意时 `contact_phone` 被脱敏后才到上游 stub，返回结果；无同意/未登记/撤销/级别不符时拒绝且
不调用下游；每次决策写审计哈希链；字段白名单与 declared_classes 生效。

**Blocked by:** 01

**Status:** done

- [x] 正向：stub 收到 `contact_phone == "138****8000"`，返回 `final_message`；`allowed=True`
- [x] 正向：`ledger.verify()` 通过、trace 可查、账本无原手机号
- [x] 负向：无同意 → CONSENT_MISSING；未登记 actor → ACTOR_NOT_ACTIVE；撤销 → CONSENT_REVOKED；
      下游 calls 为空，deny 审计存在
- [x] declared internal 且同意不含 internal → CONSENT_CLASS_MISMATCH；补齐后 allowed
- [x] `list_workflows` 正向/负向；传入越界字段 → FIELD_NOT_REGISTERED
- [x] 既有测试仍绿

## Comments

- 2026-12-26 lead: 已合并；全量 41 passed。
