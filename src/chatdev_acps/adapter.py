"""ChatDev 的 ACPs-R 侧车适配层：能力登记（ticket 01）与受控流程（ticket 02）。

本模块把「ChatDev 工作流运行」（A2A skill ``chatdev.workflow.run``）与「ChatDev 模板
目录」（MCP tool ``chatdev.workflow.list``）声明登记到共享核心的 ``ACPsGateway``；
是否放行一次交互始终由网关的登记、同意、策略与脱敏决定，本层不自行放行数据。

``run_workflow`` 组装 A2A Message 并声明 ``sensitive_personal``，经网关放行并脱敏
（如 ``contact_phone``）后才由 A2A handler 调 ``upstream.run_workflow``；
``list_workflows`` 以 ``query`` / ``limit`` 调 MCP 工具并声明 ``internal``，经网关
字段白名单、策略与审计后由 MCP handler 过滤 ``upstream.list_workflows()``。

公开属性
--------
``agent``
    ``A2AAgentStub``：``agent.calls`` 记录经网关放行/脱敏后送达的 A2A 消息。
``mcp``
    ``McpToolStub``：``mcp.calls`` 记录经网关放行后送达的工具参数。
``upstream``
    ``ChatDevUpstream``：默认 ``StubChatDev``；``StubChatDev.calls`` 记录上游收到的
    工作流调用参数（``task_prompt`` / ``template`` / ``session_name``）。

A2A handler 把已放行的消息交给 ``upstream.run_workflow``，返回 A2A Message 形状
（``parts[0]["data"]`` 为上游结果）；MCP handler 调 ``upstream.list_workflows``
并按 ``query`` / ``limit`` 过滤。
"""

from __future__ import annotations

import uuid
from copy import deepcopy
from typing import Any

from acps_refactored.adapters.a2a import A2AAgentStub
from acps_refactored.adapters.mcp import McpToolStub
from acps_refactored.gateway import ACPsGateway
from acps_refactored.models import (
    ActorState,
    CapabilityRecord,
    DataClass,
    InvocationResult,
)

from .upstream import (
    DEFAULT_SESSION_NAME,
    DEFAULT_TEMPLATE,
    ChatDevUpstream,
    StubChatDev,
)

__all__ = [
    "A2A_URL",
    "AGENT_AIC",
    "OPERATOR_AIC",
    "PURPOSE",
    "WORKFLOW_LIST_TOOL_ID",
    "WORKFLOW_SKILL_ID",
    "ChatDevACPS",
]

# demo 用黄金 AIC；生产 AIC 由 ARSP 分配，本项目不声称已注册。
AGENT_AIC = "1.2.156.3088.1.1.34C2.478BE0.3GF547.07QJ"
OPERATOR_AIC = "1.2.156.3088.1.1.34C2.478BDF.3GF600.1BZJ"
WORKFLOW_SKILL_ID = "chatdev.workflow.run"
WORKFLOW_LIST_TOOL_ID = "chatdev.workflow.list"
PURPOSE = "software-development"
A2A_URL = "http://127.0.0.1:8640/a2a"

_WORKFLOW_SKILL = {
    "id": WORKFLOW_SKILL_ID,
    "name": "ChatDev 工作流运行",
    "description": "提交软件需求并由 ChatDev 多智能体工作流执行，返回最终消息。",
}

_WORKFLOW_LIST_TOOL = {
    "name": WORKFLOW_LIST_TOOL_ID,
    "title": "ChatDev 模板目录",
    "description": "列出 ChatDev 可运行的工作流模板，可按 query 过滤并用 limit 限制数量。",
    "inputSchema": {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "limit": {"type": "integer"},
        },
    },
}


class ChatDevACPS:
    """ChatDev 侧车：显式登记 A2A 工作流智能体与 MCP 模板目录工具。"""

    def __init__(
        self, gateway: ACPsGateway, upstream: ChatDevUpstream | None = None
    ) -> None:
        self.gateway = gateway
        self.upstream: ChatDevUpstream = (
            upstream if upstream is not None else StubChatDev()
        )
        self.agent_aic = AGENT_AIC
        self.operator_aic = OPERATOR_AIC
        self.agent = A2AAgentStub(
            agent_aic=self.agent_aic,
            name="ChatDev Workflow Agent",
            description=(
                "ChatDev 工作流智能体：经 ACPs 合规网关提供 chatdev.workflow.run 能力。"
            ),
            skills=[deepcopy(_WORKFLOW_SKILL)],
            url=A2A_URL,
            handler=self._handle_workflow_message,
        )
        self.mcp = McpToolStub(
            [deepcopy(_WORKFLOW_LIST_TOOL)],
            handlers={WORKFLOW_LIST_TOOL_ID: self._handle_list_workflows},
        )

    # --------------------------------------------------------------- 登记

    def register(self) -> None:
        """登记两个能力并把智能体身份置为 ACTIVE；重复调用保持同一结果。"""
        self.gateway.register_a2a_agent(
            self.agent_aic,
            self.agent.agent_card(),
            allowed_purposes=(PURPOSE,),
            max_data_class=DataClass.SENSITIVE_PERSONAL,
            allow_raw_sensitive=False,
            endpoint=self.agent.url,
        )
        self.gateway.register_mcp_server(
            self.agent_aic,
            self.mcp.list_tools(),
            allowed_purposes=(PURPOSE,),
            max_data_class=DataClass.INTERNAL,
            allow_raw_sensitive=False,
        )
        self.gateway.register_actor(self.agent_aic, ActorState.ACTIVE)

    def capabilities(self) -> list[CapabilityRecord]:
        """返回本侧车登记的两个能力；未登记时返回空列表。"""
        registry = self.gateway.registry
        records = [
            registry.get(WORKFLOW_SKILL_ID),
            registry.get(WORKFLOW_LIST_TOOL_ID),
        ]
        return [record for record in records if record is not None]

    # ------------------------------------------------------------- 受控调用

    def run_workflow(
        self,
        *,
        actor: str,
        task_prompt: str,
        consent_id: str | None,
        template: str = DEFAULT_TEMPLATE,
        contact_phone: str | None = None,
        trace_id: str | None = None,
    ) -> InvocationResult:
        """经网关提交 ChatDev 工作流任务；声明 ``sensitive_personal``。

        网关放行并脱敏后，A2A handler 才调上游；拒绝时返回 ``allowed=False`` 且
        ``result`` / ``forwarded_payload`` 为 ``None``。``contact_phone`` 仅在非
        ``None`` 时进入 message 的 ``parts[0]["data"]``。
        """
        data: dict[str, Any] = {"task_prompt": task_prompt, "template": template}
        if contact_phone is not None:
            data["contact_phone"] = contact_phone
        message = {
            "messageId": uuid.uuid4().hex,
            "role": "ROLE_USER",
            "parts": [{"data": data}],
        }
        return self.gateway.invoke_a2a_skill(
            actor=actor,
            skill_id=WORKFLOW_SKILL_ID,
            message=message,
            purpose=PURPOSE,
            consent_id=consent_id,
            agent=self.agent,
            trace_id=trace_id,
            declared_classes=("sensitive_personal",),
        )

    def list_workflows(
        self,
        *,
        actor: str,
        consent_id: str | None,
        query: str = "",
        limit: int = 10,
        trace_id: str | None = None,
    ) -> InvocationResult:
        """经网关查询 ChatDev 模板目录；声明 ``internal``。

        参数只有已登记的 ``query`` / ``limit`` 两个字段，仍由网关的字段白名单
        校验；拒绝时返回 ``allowed=False`` 且不调用 MCP stub / 上游。
        """
        return self.gateway.invoke_mcp_tool(
            actor=actor,
            tool_name=WORKFLOW_LIST_TOOL_ID,
            arguments={"query": query, "limit": limit},
            purpose=PURPOSE,
            consent_id=consent_id,
            stub=self.mcp,
            trace_id=trace_id,
            declared_classes=("internal",),
        )

    # ------------------------------------------------------------- handler

    def _handle_workflow_message(self, message: dict) -> dict:
        """A2A handler：取已放行消息里的 data，调上游并回 A2A Message。"""
        data: dict[str, Any] = {}
        for part in message.get("parts", []):
            if isinstance(part, dict) and isinstance(part.get("data"), dict):
                data = part["data"]
                break
        task_prompt = data.get("task_prompt")
        if not isinstance(task_prompt, str) or not task_prompt:
            raise ValueError("workflow message requires parts[].data.task_prompt")
        template = data.get("template") or DEFAULT_TEMPLATE
        session_name = data.get("session_name") or DEFAULT_SESSION_NAME
        result = self.upstream.run_workflow(
            task_prompt=task_prompt,
            template=str(template),
            session_name=str(session_name),
        )
        return {
            "kind": "message",
            "messageId": uuid.uuid4().hex,
            "role": "ROLE_AGENT",
            "parts": [{"data": deepcopy(result)}],
        }

    def _handle_list_workflows(self, arguments: dict) -> dict:
        """MCP handler：调上游模板目录并按 query/limit 过滤。"""
        workflows = list(self.upstream.list_workflows())
        query = arguments.get("query")
        if isinstance(query, str) and query.strip():
            needle = query.casefold()
            workflows = [name for name in workflows if needle in name.casefold()]
        limit = arguments.get("limit")
        if isinstance(limit, int) and not isinstance(limit, bool) and limit >= 0:
            workflows = workflows[:limit]
        return {"workflows": workflows, "count": len(workflows)}
