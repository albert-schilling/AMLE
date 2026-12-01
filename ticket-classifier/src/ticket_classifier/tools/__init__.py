"""Tools from connected services, reached over the Model Context Protocol.

- ``session``: opens the session to the configured MCP server, once per command.
- ``mcp_tools``: the server's tools as Anthropic tool schemas, calls as ``ToolCall``.
- ``server``: our own policy search and customer lookup, published as an MCP server.
- ``hooks``: pre- and post-hooks around every tool call.
- ``refunds``: the refund guard, and the guarded tools of one ticket.

The rest of the app imports from here; only tests import the submodules directly.
"""

from .hooks import HookedTools, Hooks, audit_hook, run_hooked
from .mcp_tools import NoTools
from .refunds import REFUND_TOOL, guarded_tools, refund_guard
from .server import build_server
from .session import ToolServerUnavailableError, open_tools

__all__ = [
    "REFUND_TOOL",
    "HookedTools",
    "Hooks",
    "NoTools",
    "ToolServerUnavailableError",
    "audit_hook",
    "build_server",
    "guarded_tools",
    "open_tools",
    "refund_guard",
    "run_hooked",
]
