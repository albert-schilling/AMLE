"""Tools from connected services, reached over the Model Context Protocol.

- ``session``: opens the session to the configured MCP server, once per command.
- ``mcp_tools``: the server's tools as Anthropic tool schemas, calls as ``ToolCall``.

The rest of the app imports from here; only tests import the submodules directly.
"""

from .mcp_tools import NoTools
from .session import ToolServerUnavailableError, open_tools

__all__ = ["NoTools", "ToolServerUnavailableError", "open_tools"]
