"""ChatDev 的 ACPs-R 侧车适配层：登记能力、经共享网关调用、导出证据。"""

from .adapter import (
    AGENT_AIC,
    OPERATOR_AIC,
    PURPOSE,
    WORKFLOW_LIST_TOOL_ID,
    WORKFLOW_SKILL_ID,
    ChatDevACPS,
)
from .upstream import (
    ChatDevUnavailable,
    ChatDevUpstream,
    HttpChatDev,
    StubChatDev,
)

__version__ = "0.1.0"

__all__ = [
    "AGENT_AIC",
    "OPERATOR_AIC",
    "PURPOSE",
    "WORKFLOW_LIST_TOOL_ID",
    "WORKFLOW_SKILL_ID",
    "ChatDevACPS",
    "ChatDevUnavailable",
    "ChatDevUpstream",
    "HttpChatDev",
    "StubChatDev",
    "__version__",
]
