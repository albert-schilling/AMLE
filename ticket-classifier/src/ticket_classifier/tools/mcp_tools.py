"""An MCP server's tools, offered to the model like our own.

``McpTools`` turns the server's tool list into Anthropic tool schemas and its
answers into ``ToolCall``s. Opening the session is ``session.py``'s job.
"""

import json

import anyio
from anthropic.types import ToolParam
from anyio.from_thread import BlockingPortal
from mcp import ClientSession
from mcp.shared.exceptions import McpError
from mcp.types import CallToolResult, Tool
from pydantic import JsonValue

from ..models import ToolCall
from ..observability import get_loggers

logger, safe_log = get_loggers(__name__)

# A server that went away or answers too late: the call fails, the ticket goes on.
CALL_ERRORS = (McpError, anyio.BrokenResourceError, anyio.ClosedResourceError)


class NoTools:
    """No server configured: nothing to offer, nothing to call."""

    def schemas(self) -> list[ToolParam]:
        return []

    def call(self, name: str, arguments: dict[str, JsonValue]) -> ToolCall:
        return ToolCall(name=name, arguments=arguments, error=f"Unknown tool: {name}")


class McpTools:
    """An open session to one MCP server. Its tool list is read once, on opening:
    a server's tools do not change within one command.

    The session lives in the portal's event loop; ``portal.call`` runs its async
    methods from sync code and waits for the answer.
    """

    def __init__(self, session: ClientSession, portal: BlockingPortal) -> None:
        self.session = session
        self.portal = portal
        tools = portal.call(session.list_tools).tools
        self.tools = [anthropic_tool(tool) for tool in tools]
        self.names = {tool.name for tool in tools}

    def schemas(self) -> list[ToolParam]:
        """The server's tools in the shape the Anthropic API takes."""
        return self.tools

    def call(self, name: str, arguments: dict[str, JsonValue]) -> ToolCall:
        """Call a tool. Its failure comes back as an error on the call, never raised:
        the model can react to it, the ticket goes on."""

        if name not in self.names:
            return ToolCall(
                name=name, arguments=arguments, error=f"Unknown tool: {name}"
            )
        try:
            result = self.portal.call(self.session.call_tool, name, arguments)
        except CALL_ERRORS as error:
            # The detail can quote data: console only.
            safe_log.warning("Tool %s failed: %s", name, type(error).__name__)
            logger.warning("Tool %s error detail: %s", name, error)
            return ToolCall(name=name, arguments=arguments, error=str(error))

        return to_tool_call(name, arguments, result)


def anthropic_tool(tool: Tool) -> ToolParam:
    """MCP's ``inputSchema`` is JSON Schema, as the Anthropic ``input_schema``: a
    rename, not a conversion."""
    return {
        "name": tool.name,
        "description": tool.description or "",
        "input_schema": tool.inputSchema,
    }


def to_tool_call(
    name: str, arguments: dict[str, JsonValue], result: CallToolResult
) -> ToolCall:
    """The structured result if the server sent one, else the text parsed as JSON.

    A tool returning a dict sends it only as JSON text, without
    ``structuredContent``.
    """
    text = "".join(block.text for block in result.content if block.type == "text")
    if result.isError:
        return ToolCall(name=name, arguments=arguments, error=text or "tool failed")
    if result.structuredContent is not None:
        return ToolCall(name=name, arguments=arguments, result=result.structuredContent)
    try:
        parsed: JsonValue = json.loads(text)
    except json.JSONDecodeError:
        parsed = text
    value: dict[str, JsonValue] = (
        parsed if isinstance(parsed, dict) else {"result": parsed}
    )
    return ToolCall(name=name, arguments=arguments, result=value)
