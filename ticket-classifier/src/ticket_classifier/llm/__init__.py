"""Claude: the client, the prompts, and every model call, each returning data.

The rest of the app imports from here. Submodules hold the details; only tests
import those directly.
"""

from .queries import write_query
from .replies import ReplyError, draft_reply
from .strategies import choose_strategy
from .triage import TriageError, classify_ticket

__all__ = [
    "ReplyError",
    "TriageError",
    "choose_strategy",
    "classify_ticket",
    "draft_reply",
    "write_query",
]
