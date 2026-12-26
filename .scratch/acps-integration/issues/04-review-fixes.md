# 04: 代码评审修复（chatdev 两轴评审）

**What to build:** 处理 `evidence/code-review/chatdev-standards.md` 与 `chatdev-spec.md`。

**Blocked by:** 03

**Status:** done

- [x] 高：core ticket 11 合入后，重跑 demo/verify.sh；断言 ledger ts == FIXED_NOW（2026-12-26T12:00:00Z），
      report/summary 与账本时间一致
- [x] 中：`--base-url` 的 userinfo/query/fragment 不得进入报告/错误/日志（含 `health.base_url`）：
      校验并拒绝非法 base-url 或脱敏后再写；加测试（`http://alice:s3cr3t@127.0.0.1:.../?token=TOPSECRET`
      的输出不得含 s3cr3t/TOPSECRET）
- [x] 中：把「/api/workflows 200」归因写清（本分支 live-smoke 实测/补 probe 记录到 evidence）；
      docs 里与基线审计的措辞一致
- [x] M1：README 与 cli BOUNDARIES 补两条：自由文本内嵌 PII 不扫描；声明 sensitive 的无可识别模式字段不保证替换
      （同核心架构 §8-12）
- [x] F7：LIVE_NOTE 不硬编码 8080；只写「未验证真实 LLM 工作流」
- [x] F5/文档：charter「四件套」→ 五件套（含 trace.json）；GLOSSARY 的 session_name 与公开 API 对齐
      （或改为参数说明）；F9 公开方法补 docstring
- [x] F6：重跑 verify 后证据里的绝对路径指向主检出（不再出现 .worktrees/t03）；全量 pytest 全绿（原 52 + 新增）

## Comments

- 2026-12-26 lead: 已合并 ticket/04；65 passed；verify.sh 从主检出重跑 PASS；ledger ts 固定；边界/术语/安全修复落地。
