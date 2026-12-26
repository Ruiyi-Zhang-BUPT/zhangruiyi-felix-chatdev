# 01: 登记 ChatDev 工作流与模板目录能力

**What to build:** `chatdev_acps` 侧车构造 `ACPsGateway` 并登记 A2A 工作流智能体
（skill `chatdev.workflow.run`）与 MCP 模板目录工具（`chatdev.workflow.list`）；登记后
`discover(purpose="software-development")` 能找到两者；上游 Protocol、`StubChatDev` 与
`HttpChatDev`（health/list）就位。

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] `ChatDevUpstream` Protocol、`StubChatDev`、`HttpChatDev` 基础实现
- [ ] `ChatDevACPS(gateway, upstream).register()` 登记 A2A card 与 MCP tools
- [ ] 常量 AIC / capability id / purpose 正确；AIC 校验通过
- [ ] 测试断言绑定、用途、级别、字段白名单、`discover` 结果
- [ ] 无外网、无真实 LLM 依赖
