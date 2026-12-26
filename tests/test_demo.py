"""Ticket 03 公开行为：demo 证据、conformance cases 与 live-smoke。"""

from __future__ import annotations

import json
import socket
import threading
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator

import pytest

from acps_refactored.audit import AuditLedger
from acps_refactored.conformance import CONFORMANCE_SCHEMA
from chatdev_acps.adapter import (
    OPERATOR_AIC,
    PURPOSE,
    WORKFLOW_LIST_TOOL_ID,
    WORKFLOW_SKILL_ID,
)
from chatdev_acps.cli import (
    LIVE_NOTE as CLI_LIVE_NOTE,
)
from chatdev_acps.cli import (
    LIVE_SMOKE_SCHEMA,
    REPORT_SCHEMA,
    build_live_smoke_report,
    main,
    run_live_smoke,
)
from chatdev_acps.upstream import HttpChatDev

TRACE_IDS = [
    "demo-chatdev-run-allow",
    "demo-chatdev-run-deny",
    "demo-chatdev-list-allow",
]
PHONE = "13800138000"
MASKED_PHONE = "138****8000"
FIXED_NOW_ISO = "2026-12-26T12:00:00Z"
FIXED_NOW = datetime.fromisoformat("2026-12-26T12:00:00+00:00")
TASK_PROMPT = "做一个合规检查工具"
CONSENT_ID = "consent-chatdev-001"
DEMO_ARTIFACTS = (
    "report.json",
    "audit-ledger.jsonl",
    "trace.json",
    "conformance-cases.json",
    "summary.md",
)
LIVE_WORKFLOWS = [
    "ChatDev_v1.yaml",
    "deep_research_v1.yaml",
    "demo_code.yaml",
    "extra_template.yaml",
]
LIVE_NOTE = "未验证真实 LLM 工作流"


def run_demo(out: Path) -> int:
    return main(["demo", "--out", str(out)])


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_demo_writes_five_artifacts_and_report_counts(tmp_path: Path) -> None:
    out = tmp_path / "demo"
    assert run_demo(out) == 0

    for name in DEMO_ARTIFACTS:
        target = out / name
        assert target.is_file(), name
        assert target.stat().st_size > 0, name

    report = read_json(out / "report.json")
    assert report["schema"] == REPORT_SCHEMA
    assert report["engine"] == "stub"
    assert report["counts"] == {
        "cases": 3,
        "allowed": 2,
        "denied": 1,
        "masked": 1,
    }
    assert report["reason_codes"] == {"CONSENT_MISSING": 1}
    assert report["trace_ids"] == TRACE_IDS
    assert report["ledger_verify"] == [True, 3, None]
    assert report["fixed_now"] == FIXED_NOW_ISO
    assert report["generated_at"] == FIXED_NOW_ISO

    boundaries = "\n".join(report["boundaries"])
    for phrase in (
        "合成数据",
        "stub",
        "非生产",
        "非合规认证",
        "未验证真实 LLM 工作流",
        "自由文本",
        "不保证被替换",
    ):
        assert phrase in boundaries, phrase
    assert "8080" not in boundaries


def test_demo_report_paths_show_allow_mask_deny_and_catalog(tmp_path: Path) -> None:
    out = tmp_path / "demo"
    assert run_demo(out) == 0
    report = read_json(out / "report.json")
    paths = {path["trace_id"]: path for path in report["paths"]}
    assert list(paths) == TRACE_IDS

    allow = paths["demo-chatdev-run-allow"]
    assert allow["binding"] == "a2a"
    assert allow["capability_id"] == WORKFLOW_SKILL_ID
    assert allow["allowed"] is True
    assert allow["masked"] is True
    assert allow["reason_codes"] == []
    assert allow["obligations"] == ["AUDIT", "RETENTION", "MASK"]
    assert allow["effective_classes"] == ["sensitive_personal"]
    assert allow["consent_id"] == CONSENT_ID
    forwarded = allow["forwarded_payload"]["parts"][0]["data"]
    assert forwarded["task_prompt"] == TASK_PROMPT
    assert forwarded["template"] == "ChatDev_v1.yaml"
    assert forwarded["contact_phone"] == MASKED_PHONE
    # A2A handler 回的是 Message 形状，上游结果在 parts[0]["data"]。
    assert allow["result"]["kind"] == "message"
    assert allow["result"]["role"] == "ROLE_AGENT"
    upstream_result = allow["result"]["parts"][0]["data"]
    assert upstream_result["engine"] == "stub"
    assert upstream_result["status"] == "completed"
    assert upstream_result["final_message"] == f"[stub] {TASK_PROMPT}"

    deny = paths["demo-chatdev-run-deny"]
    assert deny["allowed"] is False
    assert deny["masked"] is False
    assert deny["reason_codes"] == ["CONSENT_MISSING"]
    assert deny["obligations"] == []
    assert deny["consent_id"] is None
    assert deny["forwarded_payload"] is None
    assert deny["result"] is None
    assert deny["effective_classes"] == ["sensitive_personal"]

    listing = paths["demo-chatdev-list-allow"]
    assert listing["binding"] == "mcp"
    assert listing["capability_id"] == WORKFLOW_LIST_TOOL_ID
    assert listing["allowed"] is True
    assert listing["masked"] is False
    assert listing["obligations"] == ["AUDIT", "RETENTION"]
    assert listing["effective_classes"] == ["internal"]
    assert listing["result"] == {
        "workflows": ["deep_research_v1.yaml"],
        "count": 1,
    }


def test_demo_ledger_verifies_and_trace_events_match(tmp_path: Path) -> None:
    out = tmp_path / "demo"
    assert run_demo(out) == 0

    ok, count, first_bad = AuditLedger(out / "audit-ledger.jsonl").verify()
    assert (ok, count, first_bad) == (True, 3, None)

    trace = read_json(out / "trace.json")
    assert list(trace) == TRACE_IDS
    events = [trace[trace_id] for trace_id in TRACE_IDS]
    assert [len(item) for item in events] == [1, 1, 1]
    allow, deny, listing = (item[0] for item in events)

    assert [allow["seq"], deny["seq"], listing["seq"]] == [1, 2, 3]
    assert [allow["decision"], deny["decision"], listing["decision"]] == [
        "allow",
        "deny",
        "allow",
    ]
    assert [allow["binding"], deny["binding"], listing["binding"]] == [
        "a2a",
        "a2a",
        "mcp",
    ]
    assert allow["event_type"] == "interaction.decision"
    assert allow["masked"] is True
    assert allow["obligations"] == ["AUDIT", "RETENTION", "MASK"]
    assert allow["data_classes"] == ["sensitive_personal"]
    assert allow["forwarded_digest"] != allow["request_digest"]

    assert deny["reasons"] == ["CONSENT_MISSING"]
    assert deny["masked"] is False
    assert deny["forwarded_digest"] is None
    assert deny["consent_id"] is None
    assert deny["data_classes"] == ["sensitive_personal"]

    assert listing["masked"] is False
    assert listing["obligations"] == ["AUDIT", "RETENTION"]
    assert listing["data_classes"] == ["internal"]
    assert listing["consent_id"] == CONSENT_ID


def test_demo_never_leaks_raw_phone_outside_conformance_cases(tmp_path: Path) -> None:
    out = tmp_path / "demo"
    assert run_demo(out) == 0

    for name in ("audit-ledger.jsonl", "report.json", "trace.json", "summary.md"):
        assert PHONE not in (out / name).read_text(encoding="utf-8"), name
    assert MASKED_PHONE in (out / "report.json").read_text(encoding="utf-8")
    assert MASKED_PHONE in (out / "summary.md").read_text(encoding="utf-8")

    # conformance cases 是输入快照，按核心约定保留合成原始请求供 oracle 复核。
    cases_payload = read_json(out / "conformance-cases.json")
    assert PHONE in json.dumps(cases_payload, ensure_ascii=False)


def test_demo_conformance_cases_align_with_adapter_calls(tmp_path: Path) -> None:
    out = tmp_path / "demo"
    assert run_demo(out) == 0
    payload = read_json(out / "conformance-cases.json")
    assert payload["schema"] == CONFORMANCE_SCHEMA
    cases = payload["cases"]
    assert len(cases) == 3
    assert [case["case_id"] for case in cases] == TRACE_IDS

    # 纯 JSON 往返后逐字段一致。
    assert json.loads(json.dumps(payload, ensure_ascii=False)) == payload

    trace = read_json(out / "trace.json")
    allow, deny, listing = cases
    for case in cases:
        assert set(case) == {
            "case_id",
            "capability",
            "actor_state",
            "consent",
            "request",
            "now",
            "observed",
        }
        assert case["actor_state"] == "active"
        assert case["now"] == FIXED_NOW_ISO

    # --- allow：原始 A2A message（含合成手机号）与 adapter 实际发出的 messageId 相同。
    allow_message_id = trace["demo-chatdev-run-allow"][0]["message_id"]
    assert allow["request"] == {
        "actor": OPERATOR_AIC,
        "capability_id": WORKFLOW_SKILL_ID,
        "purpose": PURPOSE,
        "declared_classes": ["sensitive_personal"],
        "payload": {
            "messageId": allow_message_id,
            "role": "ROLE_USER",
            "parts": [
                {
                    "data": {
                        "task_prompt": TASK_PROMPT,
                        "template": "ChatDev_v1.yaml",
                        "contact_phone": PHONE,
                    }
                }
            ],
        },
        "consent_id": CONSENT_ID,
        "trace_id": "demo-chatdev-run-allow",
    }
    assert allow["capability"]["id"] == WORKFLOW_SKILL_ID
    assert allow["capability"]["binding"] == "a2a"
    assert allow["capability"]["allowed_purposes"] == [PURPOSE]
    assert allow["capability"]["max_data_class"] == "sensitive_personal"
    assert allow["capability"]["allow_raw_sensitive"] is False
    assert allow["capability"]["input_fields"] is None
    assert allow["consent"] == {
        "consent_id": CONSENT_ID,
        "subject": "operator",
        "grantee": OPERATOR_AIC,
        "capability_ids": [WORKFLOW_SKILL_ID, WORKFLOW_LIST_TOOL_ID],
        "purposes": [PURPOSE],
        "data_classes": ["sensitive_personal", "internal"],
        "allow_raw": False,
        "expires_at": "2027-12-31T23:59:59Z",
        "revoked": False,
        "issuer": "",
    }
    assert allow["observed"] == {
        "allowed": True,
        "reason_codes": [],
        "obligations": ["AUDIT", "RETENTION", "MASK"],
        "effective_classes": ["sensitive_personal"],
    }

    # --- deny：无同意，consent 为 null，request.consent_id 为 null。
    deny_message_id = trace["demo-chatdev-run-deny"][0]["message_id"]
    assert deny_message_id != allow_message_id
    assert deny["consent"] is None
    assert deny["request"]["consent_id"] is None
    assert deny["request"]["declared_classes"] == ["sensitive_personal"]
    assert deny["request"]["payload"] == {
        "messageId": deny_message_id,
        "role": "ROLE_USER",
        "parts": [
            {
                "data": {
                    "task_prompt": TASK_PROMPT,
                    "template": "ChatDev_v1.yaml",
                    "contact_phone": PHONE,
                }
            }
        ],
    }
    assert deny["observed"] == {
        "allowed": False,
        "reason_codes": ["CONSENT_MISSING"],
        "obligations": [],
        "effective_classes": ["sensitive_personal"],
    }

    # --- list：MCP arguments 与 adapter 实际传入一致，声明 internal。
    assert listing["request"] == {
        "actor": OPERATOR_AIC,
        "capability_id": WORKFLOW_LIST_TOOL_ID,
        "purpose": PURPOSE,
        "declared_classes": ["internal"],
        "payload": {"query": "deep", "limit": 5},
        "consent_id": CONSENT_ID,
        "trace_id": "demo-chatdev-list-allow",
    }
    assert listing["capability"]["id"] == WORKFLOW_LIST_TOOL_ID
    assert listing["capability"]["binding"] == "mcp"
    assert listing["capability"]["input_fields"] == ["query", "limit"]
    assert listing["capability"]["max_data_class"] == "internal"
    assert listing["consent"]["consent_id"] == CONSENT_ID
    assert listing["observed"] == {
        "allowed": True,
        "reason_codes": [],
        "obligations": ["AUDIT", "RETENTION"],
        "effective_classes": ["internal"],
    }


def test_demo_rerun_into_same_directory_does_not_append_stale_ledger(
    tmp_path: Path,
) -> None:
    out = tmp_path / "demo"
    assert run_demo(out) == 0
    first = read_json(out / "report.json")
    assert run_demo(out) == 0
    second = read_json(out / "report.json")

    assert first["ledger_verify"] == [True, 3, None]
    assert second["ledger_verify"] == [True, 3, None]
    assert first["counts"] == second["counts"]
    lines = [
        line
        for line in (out / "audit-ledger.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) == 3
    assert len(read_json(out / "trace.json")["demo-chatdev-run-allow"]) == 1


@contextmanager
def _live_server(
    *,
    health_status: int = 204,
    workflows_status: int = 200,
    workflows: list[str] | None = None,
) -> Iterator[tuple[str, list[str]]]:
    """本地回环假 ChatDev：只回应 live-smoke 需要的两个 GET 端点。"""
    seen: list[str] = []
    templates = list(LIVE_WORKFLOWS if workflows is None else workflows)

    class Handler(BaseHTTPRequestHandler):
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
            seen.append(self.path)
            if self.path == "/healthz":
                detail = {"status": "ok"} if health_status == 200 else None
                self._reply(health_status, detail)
            elif self.path == "/api/workflows":
                self._reply(workflows_status, {"workflows": templates})
            else:
                self._reply(404)

        def do_POST(self) -> None:  # noqa: N802
            seen.append(f"POST {self.path}")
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


def test_live_smoke_reports_health_and_workflow_sample(tmp_path: Path) -> None:
    out = tmp_path / "live-smoke.json"
    with _live_server() as (base_url, seen):
        rc = main(
            [
                "live-smoke",
                "--out",
                str(out),
                "--base-url",
                base_url,
                "--timeout",
                "2",
            ]
        )

    assert rc == 0
    # 只探测 health 与目录；没有调用 /api/workflow/run，也没有跑真实工作流。
    assert seen == ["/healthz", "/api/workflows"]
    report = read_json(out)
    assert report["schema"] == LIVE_SMOKE_SCHEMA
    assert report["base_url"] == base_url
    assert report["reachable"] is True
    assert report["health"]["status"] == "ok"
    assert report["health"]["http_status"] == 204
    assert report["health"]["base_url"] == base_url
    assert report["workflows"] == {
        "count": len(LIVE_WORKFLOWS),
        "sample": LIVE_WORKFLOWS[:3],
    }
    assert report["engine"] == "live-health-and-catalog"
    assert report["note"] == LIVE_NOTE
    assert "error" not in report
    parsed_at = datetime.fromisoformat(report["at"].replace("Z", "+00:00"))
    assert parsed_at.tzinfo is not None


def test_live_smoke_accepts_health_200_and_short_workflow_list(tmp_path: Path) -> None:
    out = tmp_path / "live-smoke.json"
    with _live_server(
        health_status=200,
        workflows=[],
    ) as (base_url, _seen):
        rc = main(
            [
                "live-smoke",
                "--out",
                str(out),
                "--base-url",
                base_url,
                "--timeout",
                "2",
            ]
        )

    assert rc == 0
    report = read_json(out)
    assert report["reachable"] is True
    assert report["health"]["http_status"] == 200
    assert report["health"]["detail"] == {"status": "ok"}
    assert report["workflows"] == {"count": 0, "sample": []}


def test_live_smoke_unreachable_port_is_recorded_not_raised(tmp_path: Path) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    out = tmp_path / "live-smoke-down.json"
    rc = main(
        [
            "live-smoke",
            "--out",
            str(out),
            "--base-url",
            f"http://127.0.0.1:{port}",
            "--timeout",
            "0.2",
        ]
    )

    assert rc == 0
    report = read_json(out)
    assert report["schema"] == LIVE_SMOKE_SCHEMA
    assert report["reachable"] is False
    assert report["health"] is None
    assert report["workflows"] is None
    assert isinstance(report["error"], str) and report["error"]
    assert "token" not in report["error"].lower()
    assert report["engine"] == "live-health-and-catalog"
    assert report["note"] == LIVE_NOTE
    assert report["base_url"] == f"http://127.0.0.1:{port}"


def test_live_smoke_health_ok_but_catalog_error_is_unreachable(tmp_path: Path) -> None:
    out = tmp_path / "live-smoke-partial.json"
    with _live_server(workflows_status=503) as (base_url, _seen):
        rc = main(
            [
                "live-smoke",
                "--out",
                str(out),
                "--base-url",
                base_url,
                "--timeout",
                "2",
            ]
        )

    assert rc == 0
    report = read_json(out)
    assert report["reachable"] is False
    assert report["health"]["status"] == "ok"
    assert report["workflows"] is None
    assert "503" in report["error"]
    assert "token" not in report["error"].lower()


def test_cli_help_returns_zero(capsys) -> None:
    assert main(["--help"]) == 0
    assert main(["demo", "--help"]) == 0
    assert "live-smoke" in capsys.readouterr().out


def test_demo_ledger_timestamps_equal_fixed_clock_and_match_report_and_summary(
    tmp_path: Path,
) -> None:
    out = tmp_path / "demo"
    assert run_demo(out) == 0

    lines = [
        json.loads(line)
        for line in (out / "audit-ledger.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) == 3
    assert {line["ts"] for line in lines} == {FIXED_NOW_ISO}

    trace = read_json(out / "trace.json")
    for trace_id in TRACE_IDS:
        assert trace[trace_id][0]["ts"] == FIXED_NOW_ISO

    report = read_json(out / "report.json")
    assert report["generated_at"] == report["fixed_now"] == FIXED_NOW_ISO
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert f"`{FIXED_NOW_ISO}`" in summary
    # 重跑仍落固定时钟（核心 gateway.clock 提供事件 ts）。
    assert run_demo(out) == 0
    rerun_ts = {
        json.loads(line)["ts"]
        for line in (out / "audit-ledger.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    }
    assert rerun_ts == {FIXED_NOW_ISO}


def test_boundaries_in_report_and_readme_cover_known_masking_gaps(tmp_path: Path) -> None:
    out = tmp_path / "demo"
    assert run_demo(out) == 0
    report = read_json(out / "report.json")
    boundaries = report["boundaries"]
    assert len(boundaries) == 8
    assert any("自由文本" in item and "不会被扫描" in item for item in boundaries)
    assert any("不保证被替换" in item for item in boundaries)
    assert any("§8-12" in item for item in boundaries)

    readme = (
        Path(__file__).resolve().parents[1] / "README.md"
    ).read_text(encoding="utf-8")
    assert "自由文本" in readme and "不保证" in readme


def test_live_note_is_scope_only_and_never_mentions_port_8080(tmp_path: Path) -> None:
    assert CLI_LIVE_NOTE == LIVE_NOTE == "未验证真实 LLM 工作流"
    assert "8080" not in LIVE_NOTE
    out = tmp_path / "demo"
    assert run_demo(out) == 0
    for name in ("report.json", "summary.md"):
        assert "8080" not in (out / name).read_text(encoding="utf-8"), name
    assert "8080" not in json.dumps(read_json(out / "report.json"), ensure_ascii=False)


@pytest.mark.parametrize(
    "base_url",
    [
        "http://alice:s3cr3t@127.0.0.1:9/?token=TOPSECRET",
        "http://127.0.0.1:9/?token=TOPSECRET",
        "http://127.0.0.1:9/#frag-s3cr3t-TOPSECRET",
        "http://alice:s3cr3t@127.0.0.1:9",
        "ftp://127.0.0.1:9",
        "http:///nohost",
        "",
        " http://127.0.0.1:9 ",
    ],
)
def test_http_chatdev_rejects_unsafe_base_urls_without_echoing_them(
    base_url: str,
) -> None:
    with pytest.raises(ValueError) as excinfo:
        HttpChatDev(base_url)
    message = str(excinfo.value)
    assert "s3cr3t" not in message
    assert "TOPSECRET" not in message


def test_live_smoke_rejects_url_with_userinfo_or_query_token(
    tmp_path: Path, capsys
) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    secret_url = f"http://alice:s3cr3t@127.0.0.1:{port}/?token=TOPSECRET"
    out = tmp_path / "live-smoke-bad.json"

    rc = main(
        [
            "live-smoke",
            "--out",
            str(out),
            "--base-url",
            secret_url,
            "--timeout",
            "0.2",
        ]
    )
    assert rc == 1
    assert not out.exists()
    captured = capsys.readouterr()
    assert "s3cr3t" not in captured.out + captured.err
    assert "TOPSECRET" not in captured.out + captured.err
    assert "userinfo" in (captured.out + captured.err).lower()

    with pytest.raises(ValueError) as excinfo:
        build_live_smoke_report(secret_url, timeout=0.2)
    assert "s3cr3t" not in str(excinfo.value)
    assert "TOPSECRET" not in str(excinfo.value)
    assert not out.exists()

    with pytest.raises(ValueError) as excinfo:
        run_live_smoke(out, base_url=secret_url, timeout=0.2)
    assert "s3cr3t" not in str(excinfo.value)
    assert "TOPSECRET" not in str(excinfo.value)
    assert not out.exists()


def test_live_smoke_report_never_contains_credentials_after_sanitizing(
    tmp_path: Path,
) -> None:
    # 合法 URL 的 base_url / health.base_url 原样记录；报告全文不含任何凭据片段。
    out = tmp_path / "live-smoke.json"
    with _live_server() as (base_url, _seen):
        report = run_live_smoke(out, base_url=base_url + "/", timeout=2)
    assert report["base_url"] == base_url
    assert report["health"]["base_url"] == base_url
    text = out.read_text(encoding="utf-8")
    assert "s3cr3t" not in text
    assert "TOPSECRET" not in text
    assert "token" not in text.lower()
