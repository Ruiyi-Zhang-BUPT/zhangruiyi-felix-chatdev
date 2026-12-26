"""ChatDev 上游边界：降级桩与本地 ChatDev 2.0（DevAll）HTTP 客户端。

``ChatDevUpstream`` 是侧车适配层唯一依赖的上游契约。``StubChatDev`` 是模型网关不可用
时的确定性降级桩（证据中标注 ``engine=stub``）；``HttpChatDev`` 对齐 2026-12-26 实测
的本地接口：

* ``GET /healthz`` → 200/204；
* ``GET /api/workflows`` → ``{"workflows": ["ChatDev_v1.yaml", ...]}``；
* ``POST /api/workflow/run`` → JSON ``yaml_file`` / ``task_prompt`` / ``session_name``。

网络错误、非预期 HTTP 状态或响应形状不符都统一抛 ``ChatDevUnavailable``。
``base_url`` 只允许 ``scheme://host[:port][/path]``：含 userinfo（``user:pass@``）、
query 或 fragment 的 URL 在构造 ``HttpChatDev`` 时即被拒绝（错误文本不回显 URL），
因此凭据不会进入报告、错误或日志。
"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlsplit

__all__ = [
    "ChatDevUnavailable",
    "ChatDevUpstream",
    "DEFAULT_BASE_URL",
    "DEFAULT_SESSION_NAME",
    "DEFAULT_TEMPLATE",
    "HttpChatDev",
    "STUB_WORKFLOWS",
    "StubChatDev",
    "validate_base_url",
]

DEFAULT_BASE_URL = "http://127.0.0.1:8640"
DEFAULT_TEMPLATE = "ChatDev_v1.yaml"
DEFAULT_SESSION_NAME = "acps-session"
STUB_WORKFLOWS = (
    "ChatDev_v1.yaml",
    "deep_research_v1.yaml",
    "demo_code.yaml",
)


class ChatDevUnavailable(RuntimeError):
    """ChatDev 上游不可达，或 HTTP 状态/响应不符合契约。"""


def validate_base_url(base_url: str) -> str:
    """Validate and normalize a ChatDev base URL; reject credentials and query/fragment.

    Only ``http(s)://host[:port][/path]`` is accepted. Userinfo (``user:password@``),
    query strings, fragments and whitespace/control characters are rejected with a
    ``ValueError`` whose message never echoes the input, so a URL carrying a token
    cannot leak into reports, errors or logs. Trailing slashes are stripped.
    """
    raw = str(base_url)
    if not raw:
        raise ValueError("base_url must not be empty")
    if any(ch.isspace() or ord(ch) < 0x20 for ch in raw):
        raise ValueError("base_url must not contain whitespace or control characters")
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https"):
        raise ValueError("base_url must use the http or https scheme")
    if not parts.hostname:
        raise ValueError("base_url must include a host")
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        raise ValueError("base_url must not contain userinfo (user:password@)")
    if "?" in raw or "#" in raw:
        raise ValueError("base_url must not contain a query string or fragment")
    if parts.query or parts.fragment:
        raise ValueError("base_url must not contain a query string or fragment")
    return raw.rstrip("/")


@runtime_checkable
class ChatDevUpstream(Protocol):
    """ChatDev 工作流能力的上游边界。"""

    def health(self) -> dict[str, Any]:
        """Return an upstream health summary (``status``/``http_status``/...)."""
        ...

    def list_workflows(self) -> list[str]:
        """Return the available workflow template names."""
        ...

    def run_workflow(
        self,
        task_prompt: str,
        template: str = DEFAULT_TEMPLATE,
        session_name: str = DEFAULT_SESSION_NAME,
    ) -> dict[str, Any]:
        """Run one workflow task and return the upstream result object."""
        ...


class StubChatDev:
    """离线确定性降级桩（ADR-0003）；输出固定标注 ``engine=stub``。"""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def health(self) -> dict[str, Any]:
        """Return the fixed stub health summary (``engine=stub``)."""
        return {"status": "ok", "engine": "stub"}

    def list_workflows(self) -> list[str]:
        """Return the fixed three stub workflow templates."""
        return list(STUB_WORKFLOWS)

    def run_workflow(
        self,
        task_prompt: str,
        template: str = DEFAULT_TEMPLATE,
        session_name: str = DEFAULT_SESSION_NAME,
    ) -> dict[str, Any]:
        """Record the call and return a fixed ``completed`` stub result."""
        self.calls.append(
            {
                "task_prompt": task_prompt,
                "template": template,
                "session_name": session_name,
            }
        )
        return {
            "status": "completed",
            "final_message": f"[stub] {task_prompt}",
            "engine": "stub",
            "session_name": session_name,
        }


def _parse_json(raw: bytes) -> Any:
    """尽力解析 JSON 响应体；空体或非法 JSON 返回 ``None``（由调用方判错）。"""
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


class HttpChatDev:
    """本地 ChatDev 上游的 HTTP 客户端（默认 ``http://127.0.0.1:8640``）。

    ``base_url`` 经 ``validate_base_url`` 校验后才保存；含 userinfo/query/fragment
    的 URL 抛 ``ValueError``，不发起任何请求，也不把原 URL 写进异常文本。
    """

    def __init__(self, base_url: str = DEFAULT_BASE_URL, timeout: float = 10.0) -> None:
        self.base_url = validate_base_url(base_url)
        self.timeout = float(timeout)

    def health(self) -> dict[str, Any]:
        """GET ``/healthz``；200/204 返回 ok 摘要，其余情况抛 ``ChatDevUnavailable``。"""
        status, raw = self._request("GET", "/healthz")
        if status not in (200, 204):
            raise ChatDevUnavailable(
                f"ChatDev health check returned HTTP {status}: {self.base_url}/healthz"
            )
        result: dict[str, Any] = {
            "status": "ok",
            "http_status": status,
            "base_url": self.base_url,
        }
        detail = _parse_json(raw)
        if isinstance(detail, dict):
            result["detail"] = detail
        return result

    def list_workflows(self) -> list[str]:
        """GET ``/api/workflows``，返回 ``workflows`` 里的模板文件名列表。"""
        status, raw = self._request("GET", "/api/workflows")
        if status != 200:
            raise ChatDevUnavailable(
                f"ChatDev workflow list returned HTTP {status}: {self.base_url}/api/workflows"
            )
        payload = _parse_json(raw)
        workflows = payload.get("workflows") if isinstance(payload, dict) else None
        if not isinstance(workflows, list) or not all(
            isinstance(item, str) for item in workflows
        ):
            raise ChatDevUnavailable(
                "ChatDev workflow list response must be JSON with a 'workflows' string list"
            )
        return list(workflows)

    def run_workflow(
        self,
        task_prompt: str,
        template: str = DEFAULT_TEMPLATE,
        session_name: str = DEFAULT_SESSION_NAME,
    ) -> dict[str, Any]:
        """POST ``/api/workflow/run``，返回上游 JSON 对象（同步完成时含 ``final_message``）。"""
        status, raw = self._request(
            "POST",
            "/api/workflow/run",
            {
                "yaml_file": template,
                "task_prompt": task_prompt,
                "session_name": session_name,
            },
        )
        if not (200 <= status < 300):
            raise ChatDevUnavailable(
                f"ChatDev workflow run returned HTTP {status}: {self.base_url}/api/workflow/run"
            )
        payload = _parse_json(raw)
        if not isinstance(payload, dict):
            raise ChatDevUnavailable(
                "ChatDev workflow run response must be a JSON object"
            )
        return payload

    def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> tuple[int, bytes]:
        """发一次 HTTP 请求并返回 ``(status, body)``；所有传输层错误归一化。"""
        url = f"{self.base_url}{path}"
        headers = {"Accept": "application/json"}
        body: bytes | None = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return int(response.status), response.read()
        except urllib.error.HTTPError as exc:
            raise ChatDevUnavailable(
                f"ChatDev {method} {path} returned HTTP {exc.code}: {url}"
            ) from exc
        except (
            urllib.error.URLError,
            http.client.HTTPException,
            TimeoutError,
            OSError,
            ValueError,
        ) as exc:
            raise ChatDevUnavailable(
                f"ChatDev {method} {path} failed: {url}: {exc}"
            ) from exc
