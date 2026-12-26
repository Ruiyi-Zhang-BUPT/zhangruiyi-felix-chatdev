# live 验收只做健康检查与模板目录，不跑真实 LLM 工作流

2026-12-26 本分支 `live-smoke` 实测 ChatDev `GET /healthz` 204、`GET /api/workflows` 200
（42 个模板），原始记录见 `evidence/live-smoke.json` 与 `evidence/upstream-api-probe.txt`。
基线部署审计只记录了 `/healthz` 与根路径，**不含** workflow 端点，不能作为 `/api/workflows`
200 的出处。真实工作流 run 未被验证（未验证真实 LLM 工作流，模型网关可用性未探测）；v0.1 的
`live-smoke` 只调用健康检查与模板列表；工作流 run 用 `StubChatDev` 做确定性验收，证据中标注
`engine=stub`。`POST /api/workflow/run` 的 JSON 字段取自上游源码，未实测。

## 后果

- 补真实工作流验收之前不宣称「真实多智能体工作流已验收」；`/api/workflows` 的 200 与 42 个
  模板是时点快照，复测以新的 `live-smoke` 为准。
