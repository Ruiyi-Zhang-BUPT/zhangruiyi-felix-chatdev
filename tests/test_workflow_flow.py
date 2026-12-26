"""Ticket 02 公开行为：工作流运行与模板目录经网关的策略/脱敏/审计端到端。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from acps_refactored.audit import AuditLedger
from acps_refactored.gateway import ACPsGateway
from acps_refactored.models import ConsentGrant, DataClass
from chatdev_acps.adapter import (
    OPERATOR_AIC,
    PURPOSE,
    WORKFLOW_LIST_TOOL_ID,
    WORKFLOW_SKILL_ID,
    ChatDevACPS,
)
from chatdev_acps.upstream import StubChatDev

SENSITIVE_PERSONAL = DataClass.SENSITIVE_PERSONAL
INTERNAL = DataClass.INTERNAL
PHONE = "13800138000"
MASKED_PHONE = "138****8000"
PROMPT = "做一个记账应用"
STUB_TEMPLATES = ["ChatDev_v1.yaml", "deep_research_v1.yaml", "demo_code.yaml"]
FIXED_NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
UNREGISTERED_ACTOR = "1.2.156.3088.1.1.34C2.478BDF.3GF600.1BZZ"


def make_consent(**overrides: object) -> ConsentGrant:
    fields: dict[str, object] = {
        "consent_id": "c1",
        "subject": "operator",
        "grantee": OPERATOR_AIC,
        "capability_ids": (WORKFLOW_SKILL_ID, WORKFLOW_LIST_TOOL_ID),
        "purposes": (PURPOSE,),
        "data_classes": (SENSITIVE_PERSONAL, INTERNAL),
        "allow_raw": False,
        "expires_at": "2027-12-31T23:59:59Z",
    }
    fields.update(overrides)
    return ConsentGrant(**fields)  # type: ignore[arg-type]


def build_env(tmp_path: Path, upstream: StubChatDev | None = None) -> SimpleNamespace:
    ledger = AuditLedger(tmp_path / "audit-ledger.jsonl")
    gateway = ACPsGateway(ledger, clock=lambda: FIXED_NOW)
    adapter = ChatDevACPS(gateway, upstream=upstream)
    adapter.register()
    gateway.register_actor(OPERATOR_AIC)
    gateway.grant_consent(make_consent())
    return SimpleNamespace(ledger=ledger, gateway=gateway, adapter=adapter)


@pytest.fixture
def env(tmp_path: Path) -> SimpleNamespace:
    return build_env(tmp_path)


class CountingStub(StubChatDev):
    """StubChatDev 不记录目录读取；用计数的子类证明 MCP handler 确实调了上游。"""

    def __init__(self) -> None:
        super().__init__()
        self.list_calls = 0

    def list_workflows(self) -> list[str]:
        self.list_calls += 1
        return super().list_workflows()


def assert_ledger_verifies(ledger: AuditLedger, *, count: int | None = None) -> None:
    ok, total, first_bad = ledger.verify()
    assert ok is True
    assert first_bad is None
    if count is not None:
        assert total == count


def raw_ledger(ledger: AuditLedger) -> str:
    return ledger.path.read_text(encoding="utf-8")


# --------------------------------------------------------------- 正向：run


def test_run_workflow_masks_phone_before_it_reaches_the_a2a_downstream(
    env: SimpleNamespace,
) -> None:
    trace_id = "trace-run-allow"
    result = env.adapter.run_workflow(
        actor=OPERATOR_AIC,
        task_prompt=PROMPT,
        consent_id="c1",
        contact_phone=PHONE,
        trace_id=trace_id,
    )

    assert result.allowed is True
    assert result.reason_codes == []
    assert result.trace_id == trace_id
    assert result.result["kind"] == "message"
    assert result.result["role"] == "ROLE_AGENT"
    data = result.result["parts"][0]["data"]
    assert data["status"] == "completed"
    assert data["engine"] == "stub"
    assert data["session_name"] == "acps-session"
    assert data["final_message"].startswith("[stub]")
    assert data["final_message"] == f"[stub] {PROMPT}"

    # 经网关转发给 A2A stub 的 message 已脱敏；上游 handler 没有收到原手机号。
    assert len(env.adapter.agent.calls) == 1
    forwarded = env.adapter.agent.calls[0]
    assert forwarded["role"] == "ROLE_USER"
    assert len(forwarded["messageId"]) == 32
    int(forwarded["messageId"], 16)
    payload = forwarded["parts"][0]["data"]
    assert payload == {
        "task_prompt": PROMPT,
        "template": "ChatDev_v1.yaml",
        "contact_phone": MASKED_PHONE,
    }
    assert result.forwarded_payload["parts"][0]["data"]["contact_phone"] == MASKED_PHONE
    assert "MASK" in result.obligations

    # 上游 stub 收到了工作流任务（template/session 默认值经 handler 传入）。
    assert env.adapter.upstream.calls == [
        {
            "task_prompt": PROMPT,
            "template": "ChatDev_v1.yaml",
            "session_name": "acps-session",
        }
    ]
    assert PHONE not in json.dumps(env.adapter.upstream.calls, ensure_ascii=False)

    # 审计：哈希链有效、trace 可查、账本不含原始手机号。
    assert_ledger_verifies(env.ledger, count=1)
    assert PHONE not in raw_ledger(env.ledger)
    events = env.ledger.trace(trace_id)
    assert len(events) == 1
    event = events[0]
    assert event["event_type"] == "interaction.decision"
    assert event["decision"] == "allow"
    assert event["actor"] == OPERATOR_AIC
    assert event["capability_id"] == WORKFLOW_SKILL_ID
    assert event["binding"] == "a2a"
    assert event["purpose"] == PURPOSE
    assert event["consent_id"] == "c1"
    assert event["masked"] is True
    assert event["obligations"] == ["AUDIT", "RETENTION", "MASK"]
    assert "sensitive_personal" in event["data_classes"]
    assert event["message_id"] == forwarded["messageId"]
    assert event["seq"] == result.audit_seq
    assert event["request_digest"] and event["forwarded_digest"]
    assert event["request_digest"] != event["forwarded_digest"]


def test_run_workflow_uses_requested_template_and_omits_absent_contact_phone(
    env: SimpleNamespace,
) -> None:
    result = env.adapter.run_workflow(
        actor=OPERATOR_AIC,
        task_prompt=PROMPT,
        consent_id="c1",
        template="demo_code.yaml",
    )

    assert result.allowed is True
    payload = env.adapter.agent.calls[0]["parts"][0]["data"]
    assert payload == {"task_prompt": PROMPT, "template": "demo_code.yaml"}
    assert "contact_phone" not in payload
    assert env.adapter.upstream.calls == [
        {
            "task_prompt": PROMPT,
            "template": "demo_code.yaml",
            "session_name": "acps-session",
        }
    ]
    assert result.result["parts"][0]["data"]["session_name"] == "acps-session"


# ------------------------------------------------- 负向：同意/登记/撤销


@pytest.mark.parametrize("operation", ["run", "list"])
@pytest.mark.parametrize(
    ("case", "expected_reason"),
    [
        ("missing", "CONSENT_MISSING"),
        ("unregistered_actor", "ACTOR_NOT_ACTIVE"),
        ("revoked", "CONSENT_REVOKED"),
    ],
)
def test_denied_calls_return_none_and_never_reach_any_downstream(
    env: SimpleNamespace, operation: str, case: str, expected_reason: str
) -> None:
    actor = OPERATOR_AIC
    consent_id: str | None = "c1"
    if case == "missing":
        consent_id = None
    elif case == "unregistered_actor":
        actor = UNREGISTERED_ACTOR
    else:
        env.gateway.revoke_consent("c1")
    trace_id = f"trace-{operation}-{case}"

    if operation == "run":
        result = env.adapter.run_workflow(
            actor=actor,
            task_prompt=PROMPT,
            consent_id=consent_id,
            contact_phone=PHONE,
            trace_id=trace_id,
        )
    else:
        result = env.adapter.list_workflows(
            actor=actor, consent_id=consent_id, trace_id=trace_id
        )

    assert result.allowed is False
    assert expected_reason in result.reason_codes
    assert result.result is None
    assert result.forwarded_payload is None
    assert result.audit_seq is not None
    assert result.trace_id == trace_id

    # 下游（A2A stub、MCP stub、ChatDev 上游）都没有被调用。
    assert env.adapter.agent.calls == []
    assert env.adapter.mcp.calls == []
    assert env.adapter.upstream.calls == []

    events = env.ledger.trace(trace_id)
    assert len(events) == 1
    event = events[0]
    assert event["decision"] == "deny"
    assert event["event_type"] == "interaction.decision"
    assert expected_reason in event["reasons"]
    assert event["obligations"] == []
    assert event["forwarded_digest"] is None
    assert event["seq"] == result.audit_seq
    assert_ledger_verifies(env.ledger, count=1)
    assert PHONE not in raw_ledger(env.ledger)


def test_missing_consent_reasons_are_exactly_consent_missing(
    env: SimpleNamespace,
) -> None:
    result = env.adapter.run_workflow(
        actor=OPERATOR_AIC, task_prompt=PROMPT, consent_id=None
    )
    assert result.allowed is False
    assert result.reason_codes == ["CONSENT_MISSING"]


def test_unregistered_actor_reasons_are_exactly_actor_not_active(
    env: SimpleNamespace,
) -> None:
    # 给未登记 actor 一份主体/被授权人都匹配的同意，确保唯一缺口是 actor 状态。
    env.gateway.grant_consent(
        make_consent(consent_id="c-ghost", grantee=UNREGISTERED_ACTOR)
    )
    result = env.adapter.run_workflow(
        actor=UNREGISTERED_ACTOR, task_prompt=PROMPT, consent_id="c-ghost"
    )
    assert result.allowed is False
    assert result.reason_codes == ["ACTOR_NOT_ACTIVE"]


def test_revoked_consent_reasons_are_exactly_consent_revoked(
    env: SimpleNamespace,
) -> None:
    env.gateway.revoke_consent("c1")
    result = env.adapter.run_workflow(
        actor=OPERATOR_AIC, task_prompt=PROMPT, consent_id="c1"
    )
    assert result.allowed is False
    assert result.reason_codes == ["CONSENT_REVOKED"]


# ------------------------------------------------------ declared_classes 门槛


def test_run_declares_sensitive_personal_so_internal_only_consent_is_rejected(
    env: SimpleNamespace,
) -> None:
    env.gateway.grant_consent(make_consent(data_classes=(INTERNAL,)))

    denied = env.adapter.run_workflow(
        actor=OPERATOR_AIC, task_prompt=PROMPT, consent_id="c1"
    )
    assert denied.allowed is False
    assert denied.reason_codes == ["CONSENT_CLASS_MISMATCH"]
    assert env.adapter.agent.calls == []
    assert env.adapter.upstream.calls == []

    # 仅覆盖 sensitive 的同意即可放行敏感声明的 run。
    env.gateway.grant_consent(
        make_consent(consent_id="c2", data_classes=(SENSITIVE_PERSONAL,))
    )
    allowed = env.adapter.run_workflow(
        actor=OPERATOR_AIC, task_prompt=PROMPT, consent_id="c2"
    )
    assert allowed.allowed is True
    assert len(env.adapter.agent.calls) == 1
    assert len(env.adapter.upstream.calls) == 1
    assert_ledger_verifies(env.ledger, count=2)


def test_run_declares_sensitive_personal_even_without_any_pii_in_the_prompt(
    env: SimpleNamespace,
) -> None:
    env.gateway.grant_consent(make_consent(data_classes=(INTERNAL,)))
    result = env.adapter.run_workflow(
        actor=OPERATOR_AIC, task_prompt="只写一段普通需求", consent_id="c1"
    )
    assert result.allowed is False
    assert "CONSENT_CLASS_MISMATCH" in result.reason_codes
    assert "sensitive_personal" in result.effective_classes
    assert env.adapter.agent.calls == []


def test_list_declares_internal_so_sensitive_only_consent_is_rejected(
    env: SimpleNamespace,
) -> None:
    env.gateway.grant_consent(
        make_consent(data_classes=(SENSITIVE_PERSONAL,))
    )

    denied = env.adapter.list_workflows(actor=OPERATOR_AIC, consent_id="c1")
    assert denied.allowed is False
    assert denied.reason_codes == ["CONSENT_CLASS_MISMATCH"]
    assert env.adapter.mcp.calls == []

    env.gateway.grant_consent(
        make_consent(
            consent_id="c2", data_classes=(SENSITIVE_PERSONAL, INTERNAL)
        )
    )
    allowed = env.adapter.list_workflows(actor=OPERATOR_AIC, consent_id="c2")
    assert allowed.allowed is True
    assert allowed.result == {"workflows": STUB_TEMPLATES, "count": 3}
    assert len(env.adapter.mcp.calls) == 1
    assert_ledger_verifies(env.ledger, count=2)


# ---------------------------------------------------------- 正向：list


def test_list_workflows_filters_by_case_insensitive_query_and_limit(
    tmp_path: Path,
) -> None:
    spy = CountingStub()
    env = build_env(tmp_path, upstream=spy)

    trace_id = "trace-list-allow"
    result = env.adapter.list_workflows(
        actor=OPERATOR_AIC,
        consent_id="c1",
        query="DEEP",
        limit=5,
        trace_id=trace_id,
    )

    assert result.allowed is True
    assert result.trace_id == trace_id
    assert result.result == {"workflows": ["deep_research_v1.yaml"], "count": 1}
    assert env.adapter.mcp.calls == [
        (WORKFLOW_LIST_TOOL_ID, {"query": "DEEP", "limit": 5})
    ]
    assert result.forwarded_payload == {"query": "DEEP", "limit": 5}
    assert "MASK" not in result.obligations
    assert spy.list_calls == 1
    assert spy.calls == []

    limited = env.adapter.list_workflows(
        actor=OPERATOR_AIC, consent_id="c1", limit=2
    )
    assert limited.allowed is True
    assert limited.result == {"workflows": STUB_TEMPLATES[:2], "count": 2}
    assert env.adapter.mcp.calls[-1] == (
        WORKFLOW_LIST_TOOL_ID,
        {"query": "", "limit": 2},
    )
    unfiltered = env.adapter.list_workflows(actor=OPERATOR_AIC, consent_id="c1")
    assert unfiltered.result == {"workflows": STUB_TEMPLATES, "count": 3}
    assert spy.list_calls == 3

    assert_ledger_verifies(env.ledger, count=3)
    events = env.ledger.trace(trace_id)
    assert len(events) == 1
    event = events[0]
    assert event["decision"] == "allow"
    assert event["capability_id"] == WORKFLOW_LIST_TOOL_ID
    assert event["binding"] == "mcp"
    assert event["data_classes"] == ["internal"]
    assert event["obligations"] == ["AUDIT", "RETENTION"]
    assert event["masked"] is False
    assert event["seq"] == result.audit_seq


def test_list_workflows_denial_does_not_read_the_upstream_catalog(
    tmp_path: Path,
) -> None:
    spy = CountingStub()
    env = build_env(tmp_path, upstream=spy)

    denied = env.adapter.list_workflows(
        actor=OPERATOR_AIC, consent_id=None, query="deep", limit=5
    )

    assert denied.allowed is False
    assert denied.reason_codes == ["CONSENT_MISSING"]
    assert denied.result is None
    assert spy.list_calls == 0
    assert env.adapter.mcp.calls == []
    assert env.adapter.agent.calls == []
    assert spy.calls == []
    assert_ledger_verifies(env.ledger, count=1)


# ------------------------------------------------------- 字段白名单


def test_list_field_whitelist_rejects_unknown_argument_without_calling_stub(
    env: SimpleNamespace,
) -> None:
    trace_id = "trace-field-deny"
    result = env.gateway.invoke_mcp_tool(
        actor=OPERATOR_AIC,
        tool_name=WORKFLOW_LIST_TOOL_ID,
        arguments={"query": "x", "limit": 2, "evil": "y"},
        purpose=PURPOSE,
        consent_id="c1",
        stub=env.adapter.mcp,
        trace_id=trace_id,
        declared_classes=("internal",),
    )

    assert result.allowed is False
    assert result.reason_codes == ["FIELD_NOT_REGISTERED"]
    assert result.result is None
    assert result.forwarded_payload is None
    assert env.adapter.mcp.calls == []

    events = env.ledger.trace(trace_id)
    assert len(events) == 1
    assert events[0]["decision"] == "deny"
    assert "FIELD_NOT_REGISTERED" in events[0]["reasons"]
    assert events[0]["forwarded_digest"] is None
    assert_ledger_verifies(env.ledger, count=1)


# ------------------------------------------------- 混合 allow/deny 的哈希链


def test_mixed_allow_and_deny_decisions_leave_one_verifiable_hash_chain(
    env: SimpleNamespace,
) -> None:
    allowed_run = env.adapter.run_workflow(
        actor=OPERATOR_AIC,
        task_prompt=PROMPT,
        consent_id="c1",
        contact_phone=PHONE,
        trace_id="trace-mix-a",
    )
    allowed_list = env.adapter.list_workflows(
        actor=OPERATOR_AIC, consent_id="c1", query="demo", trace_id="trace-mix-b"
    )
    missing = env.adapter.run_workflow(
        actor=OPERATOR_AIC, task_prompt=PROMPT, consent_id=None, trace_id="trace-mix-c"
    )
    field = env.gateway.invoke_mcp_tool(
        actor=OPERATOR_AIC,
        tool_name=WORKFLOW_LIST_TOOL_ID,
        arguments={"query": "x", "limit": 2, "evil": "y"},
        purpose=PURPOSE,
        consent_id="c1",
        stub=env.adapter.mcp,
        trace_id="trace-mix-d",
        declared_classes=("internal",),
    )
    env.gateway.revoke_consent("c1")
    revoked = env.adapter.run_workflow(
        actor=OPERATOR_AIC, task_prompt=PROMPT, consent_id="c1", trace_id="trace-mix-e"
    )

    assert [item.allowed for item in (allowed_run, allowed_list, missing, field, revoked)] == [
        True,
        True,
        False,
        False,
        False,
    ]
    assert allowed_list.result == {"workflows": ["demo_code.yaml"], "count": 1}
    assert [item.audit_seq for item in (allowed_run, allowed_list, missing, field, revoked)] == [
        1,
        2,
        3,
        4,
        5,
    ]
    assert_ledger_verifies(env.ledger, count=5)
    records = list(env.ledger.records())
    assert [record["event_type"] for record in records] == [
        "interaction.decision"
    ] * 5
    assert [record["decision"] for record in records] == [
        "allow",
        "allow",
        "deny",
        "deny",
        "deny",
    ]
    assert [record["seq"] for record in records] == [1, 2, 3, 4, 5]
    assert [record["capability_id"] for record in records] == [
        WORKFLOW_SKILL_ID,
        WORKFLOW_LIST_TOOL_ID,
        WORKFLOW_SKILL_ID,
        WORKFLOW_LIST_TOOL_ID,
        WORKFLOW_SKILL_ID,
    ]
    assert [record["binding"] for record in records] == [
        "a2a",
        "mcp",
        "a2a",
        "mcp",
        "a2a",
    ]
    for trace_id in ("trace-mix-a", "trace-mix-b", "trace-mix-c", "trace-mix-d", "trace-mix-e"):
        assert len(env.ledger.trace(trace_id)) == 1
    assert len(env.adapter.agent.calls) == 1
    assert len(env.adapter.upstream.calls) == 1
    assert len(env.adapter.mcp.calls) == 1
    # 原始手机号从未进入审计账本或下游参数。
    raw = raw_ledger(env.ledger)
    assert PHONE not in raw
    assert PHONE not in json.dumps(env.adapter.agent.calls, ensure_ascii=False)
    assert PHONE not in json.dumps(env.adapter.upstream.calls, ensure_ascii=False)
    assert MASKED_PHONE not in raw
