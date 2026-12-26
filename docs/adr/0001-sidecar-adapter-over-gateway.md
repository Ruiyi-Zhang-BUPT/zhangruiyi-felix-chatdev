# 侧车适配层接 ACPs 合规网关，不改 ChatDev 上游

ChatDev 2.0 的部署、控制面板与验收资产已在 `chatdev-enterprise` 中；直接改其内核或重建镜像会
破坏既有可回滚性。本项目用独立仓库 `zhangruiyi-felix-chatdev` 实现 `chatdev_acps` 侧车：
登记能力、组装 A2A Message / MCP arguments、调用共享 `ACPsGateway`、导出证据。

## 后果

- 直接绕过适配层调用 `127.0.0.1:8640` 不在门禁内；验收报告写明。
- 上游 API 字段以 2026-12-26 本分支实测为准：`GET /healthz` 204、`GET /api/workflows` 200
  （`{"workflows": [...]}`，见 `evidence/live-smoke.json` 与 `evidence/upstream-api-probe.txt`）；
  `POST /api/workflow/run` 的 JSON 字段（`yaml_file`/`task_prompt`/`session_name`）取自上游源码，
  尚未实测，启用前必须复测。上游变更时按契约重测。
