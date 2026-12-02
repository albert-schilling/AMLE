"""Claude: the client, the prompts, and every model call, each returning data.

The rest of the app imports from here. Submodules hold the details; only tests
import those directly.
"""

from .client import API_ERRORS
from .queries import write_query
from .replies import ReplyError, draft_reply
from .strategies import choose_strategy
from .tool_use import ToolProvider, use_tools
from .triage import TriageError, classify_ticket

__all__ = [
    "API_ERRORS",
    "ReplyError",
    "ToolProvider",
    "TriageError",
    "choose_strategy",
    "classify_ticket",
    "draft_reply",
    "use_tools",
    "write_query",
]
