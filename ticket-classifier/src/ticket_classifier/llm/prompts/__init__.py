"""Every prompt, one file per model call; ``common`` holds the shared parts.

The rest of the app imports from here.
"""

from .queries import QUERY_SYSTEM_PROMPT, REWORD_SYSTEM_PROMPT, query_prompt
from .replies import REPLY_SYSTEM_PROMPT, reply_content
from .strategies import STRATEGY_SYSTEM_PROMPT, strategy_prompt
from .tool_use import TOOL_SYSTEM_PROMPT, tool_prompt
from .triage import TRIAGE_SYSTEM_PROMPT, triage_prompt

__all__ = [
    "QUERY_SYSTEM_PROMPT",
    "REPLY_SYSTEM_PROMPT",
    "REWORD_SYSTEM_PROMPT",
    "STRATEGY_SYSTEM_PROMPT",
    "TRIAGE_SYSTEM_PROMPT",
    "TOOL_SYSTEM_PROMPT",
    "triage_prompt",
    "query_prompt",
    "reply_content",
    "strategy_prompt",
    "tool_prompt",
]
