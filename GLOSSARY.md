# ChatDev 本地重构项目术语表

本上下文是 `zhangruiyi-felix-chatdev` 的领域语言；共享协议词（AIC、ACS、同意凭据、数据分级标签等）见程序根 `../GLOSSARY.md`。
**工作流模板**：
ChatDev 的一个 YAML 工作流文件（`yaml_file`），描述多个智能体角色的编排。
_Avoid_: 剧本、流程

**工作流任务**：
一次工作流运行请求：`task_prompt`（业务需求）+ 模板（`template`，默认 `ChatDev_v1.yaml`），
可选 `contact_phone`。公开 API `ChatDevACPS.run_workflow` 不接受 `session_name`；上游
`session_name` 在 v0.1 恒为适配层默认值 `acps-session`，不可配置。
_Avoid_: 任务、作业

**ChatDev 工作流智能体**：
经 ACPs 合规网关对外暴露的 A2A 智能体；能力 id 为 `chatdev.workflow.run`。
_Avoid_: 后端、DevAll

**模板目录**：
经 MCP 工具 `chatdev.workflow.list` 返回的可运行模板摘要清单。
_Avoid_: 列表接口

**ChatDev 上游**：
本地部署的 ChatDev 2.0（DevAll）服务，入口 `http://127.0.0.1:8640`。
_Avoid_: 系统

**侧车适配层**：
本仓库的 `chatdev_acps` 包；只组装 ACPs 信封、调用 ACPs 合规网关、导出证据。
_Avoid_: 适配器

**降级桩**：
在无法连上游或模型时用于确定性验收的 `StubChatDev`；证据中必须标 `engine=stub`。
_Avoid_: mock
