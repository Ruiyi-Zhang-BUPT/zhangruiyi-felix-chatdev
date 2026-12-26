"""Ticket 01 公开行为：ChatDev 的 ACPs-R 能力登记、发现与上游边界。"""

from __future__ import annotations

import json
import socket
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator

import pytest

from acps_refactored.aic import validate_aic
from acps_refactored.audit import AuditLedger
from acps_refactored.gateway import ACPsGateway
from acps_refactored.models import ActorState, DataClass
from chatdev_acps import __version__
from chatdev_acps.adapter import (
    AGENT_AIC,
    OPERATOR_AIC,
    PURPOSE,
    WORKFLOW_LIST_TOOL_ID,
    WORKFLOW_SKILL_ID,
    ChatDevACPS,
)
from chatdev_acps.upstream import (
    ChatDevUnavailable,
    ChatDevUpstream,
    HttpChatDev,
    StubChatDev,
)

STUB_TEMPLATES = ["ChatDev_v1.yaml", "deep_research_v1.yaml", "demo_code.yaml"]


@pytest.fixture
def gateway(tmp_path: Path) -> ACPsGateway:
    return ACPsGateway(AuditLedger(tmp_path / "audit-ledger.jsonl"))


@pytest.fixture
def adapter(gateway: ACPsGateway) -> ChatDevACPS:
    sidecar = ChatDevACPS(gateway)
    sidecar.register()
    return sidecar


def test_package_exposes_a_version() -> None:
    assert isinstance(__version__, str) and __version__


def test_documented_constants_are_valid_acps_identifiers() -> None:
    assert AGENT_AIC == "1.2.156.3088.1.1.34C2.478BE0.3GF547.07QJ"
    assert OPERATOR_AIC == "1.2.156.3088.1.1.34C2.478BDF.3GF600.1BZJ"
    assert validate_aic(AGENT_AIC, "0x1234") == AGENT_AIC
    assert validate_aic(OPERATOR_AIC, "0x1234") == OPERATOR_AIC
    assert WORKFLOW_SKILL_ID == "chatdev.workflow.run"
    assert WORKFLOW_LIST_TOOL_ID == "chatdev.workflow.list"
    assert PURPOSE == "software-development"


def test_constructor_does_not_register_until_register_is_called(
    gateway: ACPsGateway,
) -> None:
    sidecar = ChatDevACPS(gateway)
    assert sidecar.gateway is gateway
    assert isinstance(sidecar.upstream, StubChatDev)
    assert gateway.registry.list() == []
    assert gateway.registry.get_actor_state(AGENT_AIC) is None
    assert sidecar.capabilities() == []

    sidecar.register()
    assert len(gateway.registry.list()) == 2


def test_custom_upstream_is_kept(gateway: ACPsGateway) -> None:
    upstream = StubChatDev()
    sidecar = ChatDevACPS(gateway, upstream=upstream)
    assert sidecar.upstream is upstream


def test_register_is_idempotent_and_activates_the_agent(
    adapter: ChatDevACPS, gateway: ACPsGateway
) -> None:
    adapter.register()

    records = gateway.registry.list()
    assert len(records) == 2
    assert {record.capability.id for record in records} == {
        WORKFLOW_SKILL_ID,
        WORKFLOW_LIST_TOOL_ID,
    }
    assert gateway.registry.get_actor_state(AGENT_AIC) is ActorState.ACTIVE


def test_workflow_skill_is_registered_as_a2a(
    adapter: ChatDevACPS, gateway: ACPsGateway
) -> None:
    record = gateway.registry.get(WORKFLOW_SKILL_ID)
    assert record is not None
    capability = record.capability

    assert capability.binding == "a2a"
    assert capability.allowed_purposes == (PURPOSE,)
    assert capability.max_data_class is DataClass.SENSITIVE_PERSONAL
    assert capability.allow_raw_sensitive is False
    assert capability.title == "ChatDev 工作流运行"
    assert capability.input_fields is None
    assert record.agent_aic == AGENT_AIC
    assert record.endpoint == adapter.agent.url

    card = adapter.agent.agent_card()
    assert card["name"] == "ChatDev Workflow Agent"
    assert [skill["id"] for skill in card["skills"]] == [WORKFLOW_SKILL_ID]


def test_workflow_list_is_registered_as_mcp_with_field_whitelist(
    adapter: ChatDevACPS, gateway: ACPsGateway
) -> None:
    record = gateway.registry.get(WORKFLOW_LIST_TOOL_ID)
    assert record is not None
    capability = record.capability

    assert capability.binding == "mcp"
    assert capability.allowed_purposes == (PURPOSE,)
    assert capability.max_data_class is DataClass.INTERNAL
    assert capability.allow_raw_sensitive is False
    assert capability.input_fields is not None
    assert set(capability.input_fields) == {"query", "limit"}
    assert len(capability.input_fields) == 2
    assert record.agent_aic == AGENT_AIC

    tools = adapter.mcp.list_tools()
    assert [tool["name"] for tool in tools] == [WORKFLOW_LIST_TOOL_ID]
    schema = tools[0]["inputSchema"]
    assert schema["type"] == "object"
    assert set(schema["properties"]) == {"query", "limit"}
    assert schema["properties"]["query"]["type"] == "string"
    assert schema["properties"]["limit"]["type"] == "integer"


def test_discover_by_software_development_purpose_returns_both_capabilities(
    adapter: ChatDevACPS, gateway: ACPsGateway
) -> None:
    found = gateway.registry.discover(purpose=PURPOSE)

    assert len(found) == 2
    assert {record.capability.id for record in found} == {
        WORKFLOW_SKILL_ID,
        WORKFLOW_LIST_TOOL_ID,
    }
    assert {record.capability.id: record.capability.binding for record in found} == {
        WORKFLOW_SKILL_ID: "a2a",
        WORKFLOW_LIST_TOOL_ID: "mcp",
    }
    assert {record.capability.id for record in adapter.capabilities()} == {
        WORKFLOW_SKILL_ID,
        WORKFLOW_LIST_TOOL_ID,
    }

    # 数据级别上限仍能区分两个能力：internal 上限只发现模板目录。
    internal_only = gateway.registry.discover(
        purpose=PURPOSE, max_data_class=DataClass.INTERNAL
    )
    assert [record.capability.id for record in internal_only] == [
        WORKFLOW_LIST_TOOL_ID
    ]


def test_stub_health_is_deterministic() -> None:
    assert StubChatDev().health() == {"status": "ok", "engine": "stub"}


def test_stub_lists_three_fixed_templates() -> None:
    stub = StubChatDev()
    assert stub.list_workflows() == STUB_TEMPLATES

    # 调用方修改返回值不影响桩内部状态。
    listed = stub.list_workflows()
    listed.clear()
    assert stub.list_workflows() == STUB_TEMPLATES


def test_stub_run_workflow_is_deterministic_and_records_calls() -> None:
    stub = StubChatDev()

    result = stub.run_workflow("做一个记账应用")
    assert result == {
        "status": "completed",
        "final_message": "[stub] 做一个记账应用",
        "engine": "stub",
        "session_name": "acps-session",
    }
    assert stub.calls == [
        {
            "task_prompt": "做一个记账应用",
            "template": "ChatDev_v1.yaml",
            "session_name": "acps-session",
        }
    ]

    custom = stub.run_workflow(
        "做一个记账应用", template="demo_code.yaml", session_name="s-001"
    )
    assert custom["session_name"] == "s-001"
    assert custom["engine"] == "stub"
    assert stub.calls[-1] == {
        "task_prompt": "做一个记账应用",
        "template": "demo_code.yaml",
        "session_name": "s-001",
    }
    assert len(stub.calls) == 2


def test_stub_and_http_upstreams_satisfy_the_protocol() -> None:
    assert isinstance(StubChatDev(), ChatDevUpstream)
    assert isinstance(HttpChatDev("http://127.0.0.1:1"), ChatDevUpstream)


def test_agent_handler_placeholder_passes_data_to_upstream_and_returns_a2a_message(
    gateway: ACPsGateway,
) -> None:
    upstream = StubChatDev()
    sidecar = ChatDevACPS(gateway, upstream=upstream)
    message = {
        "messageId": "m-001",
        "role": "ROLE_USER",
        "parts": [
            {
                "data": {
                    "task_prompt": "做一个记账应用",
                    "template": "demo_code.yaml",
                    "contact_phone": "138****8000",
                }
            }
        ],
    }

    reply = sidecar.agent.send_message(message)

    assert reply["kind"] == "message"
    assert reply["role"] == "ROLE_AGENT"
    assert reply["parts"][0]["data"] == {
        "status": "completed",
        "final_message": "[stub] 做一个记账应用",
        "engine": "stub",
        "session_name": "acps-session",
    }
    assert upstream.calls == [
        {
            "task_prompt": "做一个记账应用",
            "template": "demo_code.yaml",
            "session_name": "acps-session",
        }
    ]
    assert sidecar.agent.calls[0]["parts"][0]["data"]["contact_phone"] == "138****8000"


def test_mcp_handler_placeholder_filters_upstream_templates(
    gateway: ACPsGateway,
) -> None:
    sidecar = ChatDevACPS(gateway)

    assert sidecar.mcp.call_tool(WORKFLOW_LIST_TOOL_ID, {}) == {
        "workflows": STUB_TEMPLATES,
        "count": 3,
    }
    assert sidecar.mcp.call_tool(
        WORKFLOW_LIST_TOOL_ID, {"query": "deep", "limit": 5}
    ) == {"workflows": ["deep_research_v1.yaml"], "count": 1}
    assert sidecar.mcp.call_tool(WORKFLOW_LIST_TOOL_ID, {"limit": 2}) == {
        "workflows": STUB_TEMPLATES[:2],
        "count": 2,
    }


def _unused_local_url() -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{sock.getsockname()[1]}"


def test_http_upstream_unreachable_raises_unavailable() -> None:
    upstream = HttpChatDev(_unused_local_url(), timeout=0.2)

    with pytest.raises(ChatDevUnavailable):
        upstream.health()
    with pytest.raises(ChatDevUnavailable):
        upstream.list_workflows()
    with pytest.raises(ChatDevUnavailable):
        upstream.run_workflow("做一个记账应用")


@contextmanager
def _http_server(
    *,
    health_status: int = 204,
    workflows_status: int = 200,
    run_status: int = 200,
) -> Iterator[tuple[str, list[dict]]]:
    """本地回环假 ChatDev：记录请求并按固定契约回应，不访问真实 8640。"""
    seen: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def _record(self, raw: bytes) -> None:
            seen.append(
                {
                    "method": self.command,
                    "path": self.path,
                    "accept": self.headers.get("Accept"),
                    "content_type": self.headers.get("Content-Type"),
                    "body": json.loads(raw.decode("utf-8")) if raw else None,
                }
            )

        def _reply(self, status: int, payload: object | None = None) -> None:
            raw = b"" if payload is None else json.dumps(payload).encode("utf-8")
            self.send_response(status)
            if payload is not None:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            if raw:
                self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            self._record(b"")
            if self.path == "/healthz":
                detail = {"status": "ok", "service": "chatdev"} if health_status == 200 else None
                self._reply(health_status, detail)
            elif self.path == "/api/workflows":
                self._reply(
                    workflows_status,
                    {"workflows": ["ChatDev_v1.yaml", "demo_code.yaml"]},
                )
            else:
                self._reply(404)

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            self._record(self.rfile.read(length))
            if self.path == "/api/workflow/run":
                self._reply(
                    run_status,
                    {
                        "status": "completed",
                        "final_message": "[live] done",
                        "token_usage": {"total_tokens": 0},
                        "output_dir": "/tmp/chatdev-out",
                    },
                )
            else:
                self._reply(404)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", seen
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_http_health_accepts_204_and_normalizes_trailing_slash() -> None:
    with _http_server(health_status=204) as (base_url, seen):
        upstream = HttpChatDev(f"{base_url}/", timeout=2.0)
        result = upstream.health()

    assert upstream.base_url == base_url
    assert result["status"] == "ok"
    assert result["http_status"] == 204
    assert [item["path"] for item in seen] == ["/healthz"]


def test_http_health_accepts_200_and_keeps_json_detail() -> None:
    with _http_server(health_status=200) as (base_url, seen):
        result = HttpChatDev(base_url, timeout=2.0).health()

    assert result["status"] == "ok"
    assert result["http_status"] == 200
    assert result["detail"] == {"status": "ok", "service": "chatdev"}
    assert [item["path"] for item in seen] == ["/healthz"]


def test_http_health_non_204_raises_unavailable() -> None:
    with _http_server(health_status=503) as (base_url, seen):
        with pytest.raises(ChatDevUnavailable):
            HttpChatDev(base_url, timeout=2.0).health()

    assert [item["path"] for item in seen] == ["/healthz"]


def test_http_list_workflows_parses_workflows_list() -> None:
    with _http_server() as (base_url, seen):
        workflows = HttpChatDev(base_url, timeout=2.0).list_workflows()

    assert workflows == ["ChatDev_v1.yaml", "demo_code.yaml"]
    assert seen == [
        {
            "method": "GET",
            "path": "/api/workflows",
            "accept": "application/json",
            "content_type": None,
            "body": None,
        }
    ]


def test_http_list_workflows_non_200_raises_unavailable() -> None:
    with _http_server(workflows_status=500) as (base_url, _seen):
        with pytest.raises(ChatDevUnavailable):
            HttpChatDev(base_url, timeout=2.0).list_workflows()


def test_http_run_workflow_posts_expected_json_with_accept_header() -> None:
    with _http_server() as (base_url, seen):
        result = HttpChatDev(base_url, timeout=2.0).run_workflow(
            "做一个记账应用", template="demo_code.yaml", session_name="s-001"
        )

    assert result["status"] == "completed"
    assert result["final_message"] == "[live] done"
    assert len(seen) == 1
    request = seen[0]
    assert request["method"] == "POST"
    assert request["path"] == "/api/workflow/run"
    assert request["accept"] == "application/json"
    assert request["content_type"] == "application/json"
    assert request["body"] == {
        "yaml_file": "demo_code.yaml",
        "task_prompt": "做一个记账应用",
        "session_name": "s-001",
    }


def test_http_run_workflow_defaults_to_chatdev_template_and_session() -> None:
    with _http_server() as (base_url, seen):
        HttpChatDev(base_url, timeout=2.0).run_workflow("做一个记账应用")

    assert seen[0]["body"] == {
        "yaml_file": "ChatDev_v1.yaml",
        "task_prompt": "做一个记账应用",
        "session_name": "acps-session",
    }


def test_http_run_workflow_non_2xx_raises_unavailable() -> None:
    with _http_server(run_status=502) as (base_url, _seen):
        with pytest.raises(ChatDevUnavailable):
            HttpChatDev(base_url, timeout=2.0).run_workflow("做一个记账应用")
