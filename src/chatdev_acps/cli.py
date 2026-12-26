"""ChatDev × ACPs-R CLI：确定性 demo 证据与 live-smoke 探测（ticket 03）。

``demo --out DIR``
    用固定时钟 ``2026-12-26T12:00:00Z``、合成手机号与 ``StubChatDev`` 进程内降级桩
    跑三条路径：① 带同意运行工作流（允许并脱敏）；② 无同意运行工作流（拒绝，
    ``CONSENT_MISSING``）；③ 带同意查询模板目录（允许，MCP 字段白名单内）。
    写出 ``report.json``、``audit-ledger.jsonl``、``trace.json``、
    ``conformance-cases.json``、``summary.md`` 五个证据文件。
    一致性用例复用共享核心的 ``acps-r-conformance/v0.1`` API，capability 取自
    registry，request 为 adapter 实际发出的原始 message / arguments（不因脱敏改写），
    ``now`` 固定为 demo 时钟。

``live-smoke --out FILE [--base-url URL] [--timeout SECONDS]``
    用 ``HttpChatDev`` 实测 ``/healthz`` 与 ``/api/workflows``，写
    ``acps-r-chatdev-live-smoke/v0.1`` 报告；不可达时如实记录 ``reachable=false``
    与 error 文本（不包含任何 token），不运行真实工作流。

边界：合成数据、stub、非生产、非合规认证、未验证真实 LLM 工作流，以及核心架构 §8
的 PII 扫描/替换边界。详见 ``BOUNDARIES``。

``--base-url`` 只接受 ``http(s)://host[:port][/path]``：含 userinfo、query 或
fragment 的 URL 被拒绝（退出码 1，错误文本不回显 URL，不写报告）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from acps_refactored import reasons as acps_reasons
from acps_refactored.audit import AuditLedger
from acps_refactored.conformance import (
    case_from_observation,
    export_conformance_cases,
    observed_from_result,
)
from acps_refactored.gateway import ACPsGateway
from acps_refactored.models import (
    Capability,
    ConsentGrant,
    DataClass,
    InvocationResult,
    PolicyRequest,
)

from . import __version__
from .adapter import (
    AGENT_AIC,
    OPERATOR_AIC,
    PURPOSE,
    WORKFLOW_LIST_TOOL_ID,
    WORKFLOW_SKILL_ID,
    ChatDevACPS,
)
from .upstream import (
    DEFAULT_BASE_URL,
    ChatDevUnavailable,
    HttpChatDev,
    StubChatDev,
)

__all__ = [
    "BOUNDARIES",
    "CONSENT_ID",
    "FIXED_NOW",
    "LIVE_SMOKE_SCHEMA",
    "REPORT_SCHEMA",
    "TRACE_IDS",
    "build_live_smoke_report",
    "build_parser",
    "main",
    "run_demo",
    "run_live_smoke",
]

REPORT_SCHEMA = "acps-r-chatdev-demo-report/v0.1"
LIVE_SMOKE_SCHEMA = "acps-r-chatdev-live-smoke/v0.1"

FIXED_NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
CONSENT_ID = "consent-chatdev-001"
SYNTHETIC_PHONE = "13800138000"
MASKED_PHONE = "138****8000"
TASK_PROMPT = "做一个合规检查工具"
TEMPLATE = "ChatDev_v1.yaml"

RUN_ALLOW_TRACE = "demo-chatdev-run-allow"
RUN_DENY_TRACE = "demo-chatdev-run-deny"
LIST_ALLOW_TRACE = "demo-chatdev-list-allow"
TRACE_IDS: tuple[str, ...] = (RUN_ALLOW_TRACE, RUN_DENY_TRACE, LIST_ALLOW_TRACE)

#: demo 每次重跑都会重建的五个证据文件（避免旧账本被追加）。
ARTIFACT_FILES: tuple[str, ...] = (
    "report.json",
    "audit-ledger.jsonl",
    "trace.json",
    "conformance-cases.json",
    "summary.md",
)

LIVE_NOTE = "未验证真实 LLM 工作流"
LIVE_ENGINE = "live-health-and-catalog"

BOUNDARIES: tuple[str, ...] = (
    "合成数据：任务文本、手机号与同意凭据均为演示用合成数据，不含真实个人信息；"
    "conformance-cases.json 按核心约定保留合成原始请求快照供独立 oracle 复核，"
    "其余证据文件不含原始手机号。",
    "stub：engine=stub，ChatDev 上游为进程内 StubChatDev 降级桩，返回固定结果，"
    "未调用真实 LLM 或真实 ChatDev 工作流。",
    "非生产：本 demo 仅用于本地证据与联调，不代表生产部署、生产可用性或服务等级。",
    "非合规认证：不构成 393 号文合规认证、测评通过或法律意见。",
    "未验证真实 LLM 工作流：live-smoke 只实测 /healthz 与 /api/workflows，"
    "未运行真实工作流，也未探测模型网关是否可用。",
    "账本是本地 SM3 哈希链，只写摘要、分级与决定，不含原始载荷；"
    "无法独自发现整链重写或末尾截断。",
    "PII 扫描边界（核心架构 §8-12）：v0.1 只对整值精确匹配的叶子字段脱敏；"
    "task_prompt 等自由文本里内嵌的手机号、邮箱、身份证号不会被扫描或改写。",
    "声明 sensitive 的字段若没有可识别模式，不保证被替换：本适配层无条件声明 "
    "sensitive_personal，MASK 义务成立不代表载荷已改写；生产启用前需要核心 "
    "fail-closed 或接入分类字典。",
)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _utc_iso(value: datetime) -> str:
    """Render an aware datetime as UTC ISO-8601 with a ``Z`` suffix."""
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _utc_now_iso() -> str:
    """Current UTC instant, second precision, ``Z`` suffix."""
    return _utc_iso(datetime.now(timezone.utc).replace(microsecond=0))


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _demo_consent() -> ConsentGrant:
    """Synthetic consent covering both capabilities, purpose and data classes."""
    return ConsentGrant(
        consent_id=CONSENT_ID,
        subject="operator",
        grantee=OPERATOR_AIC,
        capability_ids=(WORKFLOW_SKILL_ID, WORKFLOW_LIST_TOOL_ID),
        purposes=(PURPOSE,),
        data_classes=(DataClass.SENSITIVE_PERSONAL, DataClass.INTERNAL),
        allow_raw=False,
        expires_at="2027-12-31T23:59:59Z",
    )


def _workflow_message(message_id: str, *, masked: bool) -> dict[str, Any]:
    """The exact A2A Message shape ``ChatDevACPS.run_workflow`` assembles."""
    return {
        "messageId": message_id,
        "role": "ROLE_USER",
        "parts": [
            {
                "data": {
                    "task_prompt": TASK_PROMPT,
                    "template": TEMPLATE,
                    "contact_phone": (
                        MASKED_PHONE if masked else SYNTHETIC_PHONE
                    ),
                }
            }
        ],
    }


def _case_for(
    *,
    trace_id: str,
    capability: Capability,
    consent: ConsentGrant | None,
    declared_classes: tuple[DataClass, ...],
    payload: Any,
    consent_id: str | None,
    result: InvocationResult,
) -> dict[str, Any]:
    """Build one oracle case from the exact inputs the adapter/gateway used."""
    request = PolicyRequest(
        actor=OPERATOR_AIC,
        capability_id=capability.id,
        purpose=PURPOSE,
        declared_classes=declared_classes,
        payload=payload,
        consent_id=consent_id,
        trace_id=trace_id,
    )
    return case_from_observation(
        trace_id,
        capability=capability,
        actor_state="active",
        consent=consent,
        request=request,
        now=FIXED_NOW,
        observed=observed_from_result(result),
    )


def _path_entry(
    name: str,
    *,
    capability: Capability,
    consent_id: str | None,
    result: InvocationResult,
) -> dict[str, Any]:
    return {
        "name": name,
        "trace_id": result.trace_id,
        "binding": capability.binding,
        "capability_id": capability.id,
        "purpose": PURPOSE,
        "consent_id": consent_id,
        "allowed": bool(result.allowed),
        "masked": acps_reasons.OBLIGATION_MASK in result.obligations,
        "obligations": list(result.obligations),
        "reason_codes": list(result.reason_codes),
        "effective_classes": [
            DataClass.from_value(item).value for item in result.effective_classes
        ],
        "audit_seq": result.audit_seq,
        "forwarded_payload": result.forwarded_payload,
        "result": result.result,
    }


# ---------------------------------------------------------------------------
# demo
# ---------------------------------------------------------------------------


def _summary_markdown(report: dict[str, Any]) -> str:
    counts = report["counts"]
    ok, records, first_bad = report["ledger_verify"]
    lines = [
        "# ChatDev × ACPs-R demo 摘要",
        "",
        f"- 生成时间（固定时钟）：`{report['generated_at']}`",
        f"- 报告 schema：`{report['schema']}` · 引擎：`{report['engine']}`"
        "（StubChatDev 进程内降级桩）",
        f"- 操作者：`{report['actor']}` · 智能体：`{report['agent']}`",
        "",
        "## 三条路径",
        "",
        "| 路径 | trace_id | 绑定 | 能力 | 决定 | 理由码 | 义务 | 转发载荷 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for path in report["paths"]:
        decision = "allow" if path["allowed"] else "deny"
        reason_text = ", ".join(path["reason_codes"]) or "—"
        obligation_text = ", ".join(path["obligations"]) or "—"
        if not path["allowed"]:
            forwarded = "不转发（下游未调用）"
        elif path["masked"]:
            forwarded = f"已脱敏（contact_phone → {MASKED_PHONE}）"
        else:
            forwarded = "原样转发（字段白名单内）"
        lines.append(
            f"| {path['name']} | `{path['trace_id']}` | {path['binding']} | "
            f"`{path['capability_id']}` | {decision} | {reason_text} | "
            f"{obligation_text} | {forwarded} |"
        )
    reason_text = (
        ", ".join(
            f"{code} ×{count}" for code, count in report["reason_codes"].items()
        )
        or "—"
    )
    lines.extend(
        [
            "",
            "## 计数与核验",
            "",
            f"- 用例 {counts['cases']} 条：允许 {counts['allowed']}，拒绝 "
            f"{counts['denied']}，脱敏 {counts['masked']} 次。",
            f"- 理由码：{reason_text}。",
            f"- 审计账本：{records} 条记录，verify={str(ok).lower()}"
            f"（first_bad_seq={first_bad}）。",
            f"- 一致性用例：`conformance-cases.json`（{counts['cases']} 条，"
            "schema `acps-r-conformance/v0.1`），供独立 oracle 的 `check-trace` 复核。",
            "",
            "## 证据文件",
            "",
            "- `report.json` — 机器可读的计数、理由码、ledger_verify、路径决定与边界。",
            "- `audit-ledger.jsonl` — SM3 哈希链账本（只含摘要/分级/决定）。",
            "- `trace.json` — 三条 trace_id 各自的账本事件。",
            "- `conformance-cases.json` — 一致性用例（原始请求快照 + observed；含合成手机号）。",
            "- `summary.md` — 本摘要。",
            "",
            "## 边界",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in report["boundaries"])
    lines.extend(
        [
            "",
            "复跑：`.venv/bin/python -m chatdev_acps.cli demo --out evidence/demo`；"
            "`scripts/verify.sh` 串起 pytest、demo 与独立 oracle 的 `check-trace` / "
            "`verify-ledger`。",
            "",
        ]
    )
    return "\n".join(lines)


def run_demo(out_dir: str | Path) -> dict[str, Any]:
    """Run the deterministic synthetic demo, write five evidence files, return report."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name in ARTIFACT_FILES:
        target = out / name
        if target.is_file() or target.is_symlink():
            target.unlink()

    ledger = AuditLedger(out / "audit-ledger.jsonl")
    gateway = ACPsGateway(ledger, clock=lambda: FIXED_NOW)
    upstream = StubChatDev()
    adapter = ChatDevACPS(gateway, upstream=upstream)
    adapter.register()
    gateway.register_actor(OPERATOR_AIC)
    consent = gateway.grant_consent(_demo_consent())

    # ① 带同意运行工作流 → 允许并脱敏；② 无同意 → CONSENT_MISSING；③ 带同意查目录 → 允许。
    run_allow = adapter.run_workflow(
        actor=OPERATOR_AIC,
        task_prompt=TASK_PROMPT,
        consent_id=CONSENT_ID,
        template=TEMPLATE,
        contact_phone=SYNTHETIC_PHONE,
        trace_id=RUN_ALLOW_TRACE,
    )
    run_deny = adapter.run_workflow(
        actor=OPERATOR_AIC,
        task_prompt=TASK_PROMPT,
        consent_id=None,
        template=TEMPLATE,
        contact_phone=SYNTHETIC_PHONE,
        trace_id=RUN_DENY_TRACE,
    )
    list_allow = adapter.list_workflows(
        actor=OPERATOR_AIC,
        consent_id=CONSENT_ID,
        query="deep",
        limit=5,
        trace_id=LIST_ALLOW_TRACE,
    )

    if not run_allow.allowed or run_deny.allowed or not list_allow.allowed:
        raise RuntimeError(
            "demo invariant violated: allow/deny outcomes are not as expected"
        )
    if len(upstream.calls) != 1:
        raise RuntimeError(
            "demo invariant violated: upstream workflow must be called exactly once"
        )

    # 原始 A2A message 的 messageId 记录在账本里（脱敏不改变 messageId）；
    # 用它与实际转发载荷交叉验证，确保 conformance case 的 payload 就是实际原始 message。
    allow_events = ledger.trace(RUN_ALLOW_TRACE)
    deny_events = ledger.trace(RUN_DENY_TRACE)
    if len(allow_events) != 1 or len(deny_events) != 1:
        raise RuntimeError("demo invariant violated: expected one ledger event per trace")
    for event in (*allow_events, *deny_events):
        if event.get("ts") != _utc_iso(FIXED_NOW):
            raise RuntimeError(
                "demo invariant violated: ledger ts does not equal the fixed clock"
            )
    allow_message_id = str(allow_events[0]["message_id"])
    deny_message_id = str(deny_events[0]["message_id"])
    if run_allow.forwarded_payload != _workflow_message(
        allow_message_id, masked=True
    ):
        raise RuntimeError(
            "demo invariant violated: forwarded allow payload is not the masked message"
        )

    registry = gateway.registry
    run_record = registry.get(WORKFLOW_SKILL_ID)
    list_record = registry.get(WORKFLOW_LIST_TOOL_ID)
    if run_record is None or list_record is None:
        raise RuntimeError("demo invariant violated: capabilities are not registered")
    run_capability = run_record.capability
    list_capability = list_record.capability

    cases: list[dict[str, Any]] = [
        _case_for(
            trace_id=RUN_ALLOW_TRACE,
            capability=run_capability,
            consent=consent,
            declared_classes=(DataClass.SENSITIVE_PERSONAL,),
            payload=_workflow_message(allow_message_id, masked=False),
            consent_id=CONSENT_ID,
            result=run_allow,
        ),
        _case_for(
            trace_id=RUN_DENY_TRACE,
            capability=run_capability,
            consent=None,
            declared_classes=(DataClass.SENSITIVE_PERSONAL,),
            payload=_workflow_message(deny_message_id, masked=False),
            consent_id=None,
            result=run_deny,
        ),
        _case_for(
            trace_id=LIST_ALLOW_TRACE,
            capability=list_capability,
            consent=consent,
            declared_classes=(DataClass.INTERNAL,),
            payload={"query": "deep", "limit": 5},
            consent_id=CONSENT_ID,
            result=list_allow,
        ),
    ]

    paths = [
        _path_entry(
            "run-workflow-allow",
            capability=run_capability,
            consent_id=CONSENT_ID,
            result=run_allow,
        ),
        _path_entry(
            "run-workflow-deny",
            capability=run_capability,
            consent_id=None,
            result=run_deny,
        ),
        _path_entry(
            "list-workflows-allow",
            capability=list_capability,
            consent_id=CONSENT_ID,
            result=list_allow,
        ),
    ]
    for path in paths:
        if path["allowed"]:
            forwarded_text = json.dumps(path["forwarded_payload"], ensure_ascii=False)
            if SYNTHETIC_PHONE in forwarded_text:
                raise RuntimeError(
                    "demo invariant violated: forwarded payload is not masked"
                )

    export_conformance_cases(cases, out / "conformance-cases.json")

    trace = {trace_id: ledger.trace(trace_id) for trace_id in TRACE_IDS}
    _write_json(out / "trace.json", trace)

    ok, record_count, first_bad_seq = ledger.verify()
    if not ok:
        raise RuntimeError(
            f"demo invariant violated: ledger verify failed at seq {first_bad_seq}"
        )

    reason_counts: dict[str, int] = {}
    for path in paths:
        for code in path["reason_codes"]:
            reason_counts[code] = reason_counts.get(code, 0) + 1
    allowed_count = sum(1 for path in paths if path["allowed"])
    masked_count = sum(1 for path in paths if path["masked"])

    report: dict[str, Any] = {
        "schema": REPORT_SCHEMA,
        "version": __version__,
        "generated_at": _utc_iso(FIXED_NOW),
        "fixed_now": _utc_iso(FIXED_NOW),
        "engine": "stub",
        "actor": OPERATOR_AIC,
        "agent": AGENT_AIC,
        "counts": {
            "cases": len(paths),
            "allowed": allowed_count,
            "denied": len(paths) - allowed_count,
            "masked": masked_count,
        },
        "reason_codes": reason_counts,
        "trace_ids": list(TRACE_IDS),
        "ledger_verify": [ok, record_count, first_bad_seq],
        # 与核心 demo 报告同形的别名（core: report["ledger"]["verify"]）。
        "ledger": {"verify": [ok, record_count, first_bad_seq]},
        "ledger_file": "audit-ledger.jsonl",
        "trace_file": "trace.json",
        "cases_file": "conformance-cases.json",
        "summary_file": "summary.md",
        "paths": paths,
        "boundaries": list(BOUNDARIES),
    }

    _write_json(out / "report.json", report)
    summary_text = _summary_markdown(report)
    (out / "summary.md").write_text(summary_text, encoding="utf-8")

    # 防御性：合成的原始手机号只允许出现在 conformance-cases.json 的输入快照里。
    for name in ("audit-ledger.jsonl", "report.json", "trace.json", "summary.md"):
        text = (out / name).read_text(encoding="utf-8")
        if SYNTHETIC_PHONE in text:
            raise RuntimeError(
                f"demo invariant violated: raw synthetic phone leaked into {name}"
            )

    return report


# ---------------------------------------------------------------------------
# live-smoke
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(
    r"(?i)\b(token|access_token|refresh_token|id_token|authorization|password|passwd|"
    r"secret|api_key|apikey|key|sig|signature|x-amz-signature|x-amz-credential)"
    r"=[^\s&]+"
)
_USERINFO_RE = re.compile(r"://[^/@\s]+@")


def _redact_error(text: str) -> str:
    """Keep error strings free of credentials (URL userinfo / query tokens)."""
    text = _USERINFO_RE.sub("://", text)
    return _TOKEN_RE.sub(lambda match: f"{match.group(1)}=***", text)


def build_live_smoke_report(
    base_url: str = DEFAULT_BASE_URL, timeout: float = 10.0
) -> dict[str, Any]:
    """Probe ``/healthz`` and ``/api/workflows``; always return a report.

    Probe failures are recorded as ``reachable=false`` instead of raising. A
    ``base_url`` carrying userinfo/query/fragment raises ``ValueError`` before any
    request or report is made, with an error message that never echoes the URL.
    """
    client = HttpChatDev(base_url, timeout=timeout)
    report: dict[str, Any] = {
        "schema": LIVE_SMOKE_SCHEMA,
        "at": _utc_now_iso(),
        "base_url": client.base_url,
        "reachable": False,
        "health": None,
        "workflows": None,
        "engine": LIVE_ENGINE,
        "note": LIVE_NOTE,
    }
    try:
        health = client.health()
    except ChatDevUnavailable as exc:
        report["error"] = _redact_error(str(exc))
        return report
    report["health"] = health
    try:
        workflows = client.list_workflows()
    except ChatDevUnavailable as exc:
        report["error"] = _redact_error(str(exc))
        return report
    report["workflows"] = {
        "count": len(workflows),
        "sample": workflows[:3],
    }
    report["reachable"] = True
    return report


def run_live_smoke(
    out_file: str | Path,
    base_url: str = DEFAULT_BASE_URL,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Measure the live ChatDev health/catalog endpoints and write the JSON report."""
    report = build_live_smoke_report(base_url=base_url, timeout=timeout)
    _write_json(Path(out_file), report)
    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chatdev-acps",
        description=(
            "ChatDev 的 ACPs-R 侧车 CLI：确定性 demo 证据（stub）与 live-smoke 探测。"
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"chatdev-acps {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    demo = subparsers.add_parser(
        "demo",
        help="生成 demo 证据五件套（report/ledger/trace/cases/summary）",
        description=(
            "固定时钟、合成数据与 StubChatDev 跑通三条路径并写出五个证据文件。"
        ),
    )
    demo.add_argument(
        "--out",
        metavar="DIR",
        default="evidence/demo",
        help="输出目录（默认 evidence/demo）",
    )

    live = subparsers.add_parser(
        "live-smoke",
        help="实测 ChatDev /healthz 与 /api/workflows 并写 JSON 报告",
        description=(
            "用 HttpChatDev 探测 health 与模板目录；不可达时记录 reachable=false，"
            "不运行真实工作流。"
        ),
    )
    live.add_argument(
        "--out",
        metavar="FILE",
        required=True,
        help="live-smoke JSON 报告路径",
    )
    live.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        metavar="URL",
        help=f"ChatDev 基地址（默认 {DEFAULT_BASE_URL}）",
    )
    live.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        metavar="SECONDS",
        help="每次 HTTP 请求的超时秒数（默认 10）",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point; returns a process exit code instead of raising SystemExit."""
    parser = build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return code if isinstance(code, int) else 1

    try:
        if args.command == "demo":
            report = run_demo(args.out)
            counts = report["counts"]
            print(
                "demo: wrote "
                f"{args.out} — cases={counts['cases']} allowed={counts['allowed']} "
                f"denied={counts['denied']} masked={counts['masked']} "
                f"ledger_verify={report['ledger_verify']}"
            )
            return 0
        if args.command == "live-smoke":
            report = run_live_smoke(
                args.out, base_url=args.base_url, timeout=args.timeout
            )
            print(
                f"live-smoke: reachable={str(report['reachable']).lower()} "
                f"wrote {args.out}"
            )
            if report["reachable"]:
                print(
                    "live-smoke: health="
                    f"{report['health'].get('status')} "
                    f"workflows={report['workflows']['count']}"
                )
            else:
                print(f"live-smoke: error={report.get('error', '')}")
            return 0
    except Exception as exc:  # noqa: BLE001 - report a clean CLI error, don't traceback
        print(
            f"{args.command}: error: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
