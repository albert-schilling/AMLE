"""Tools from an MCP server, offered to the model like our own.

The MCP client is async, the workflow is sync. One session is opened per command and
kept open in a blocking portal: an event loop in a background thread. Sync code calls
into it with ``portal.call``. A stdio server is a subprocess, so this starts it once,
not once per call.
"""

import json
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import (
    AbstractAsyncContextManager,
    ExitStack,
    asynccontextmanager,
    contextmanager,
)
from datetime import timedelta

import anyio
from anthropic.types import ToolParam
from anyio.from_thread import BlockingPortal, start_blocking_portal
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP
from mcp.shared.exceptions import McpError
from mcp.shared.memory import create_connected_server_and_client_session
from mcp.types import CallToolResult, Tool
from pydantic import JsonValue

from ..config import Settings
from ..models import ToolCall
from ..observability import get_loggers

logger, safe_log = get_loggers(__name__)

Connect = Callable[[], AbstractAsyncContextManager[ClientSession]]
"""Opens an initialized session for the length of an ``async with``."""

# A server that went away or answers too late: the call fails, the ticket goes on.
CALL_ERRORS = (McpError, anyio.BrokenResourceError, anyio.ClosedResourceError)


class ToolServerUnavailableError(RuntimeError):
    """The configured MCP server could not be started or did not answer."""


class NoTools:
    """No server configured: nothing to offer, nothing to call."""

    def schemas(self) -> list[ToolParam]:
        return []

    def call(self, name: str, arguments: dict[str, JsonValue]) -> ToolCall:
        return ToolCall(name=name, arguments=arguments, error=f"Unknown tool: {name}")


class McpTools:
    """An open session to one MCP server. Its tool list is read once, on opening:
    a server's tools do not change within one command."""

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


@contextmanager
def open_tools(connect: Connect) -> Generator[McpTools]:
    """Open one session for the whole ``with`` block, and close it after.

    Raises ``ToolServerUnavailableError`` if the server cannot be started or does
    not answer. Errors of the ``with`` block itself pass through unchanged.
    """
    with start_blocking_portal() as portal, ExitStack() as stack:
        try:
            session = stack.enter_context(portal.wrap_async_context_manager(connect()))
            tools = McpTools(session, portal)
        except Exception as error:
            cause = startup_error(error)
            if cause is None:
                raise
            raise ToolServerUnavailableError(
                f"MCP server not available: {type(cause).__name__}: {cause}"
            ) from error
        try:
            yield tools
        except BaseException:
            # Close the session as on success, then raise the caller's own error:
            # passed into the SDK's task group, it would come out wrapped in an
            # ExceptionGroup.
            stack.close()
            raise


def startup_error(error: Exception) -> Exception | None:
    """The error that tells why the server did not start, or None if ``error`` is
    something else. The SDK's task groups wrap it in an ``ExceptionGroup``."""
    while isinstance(error, ExceptionGroup) and len(error.exceptions) == 1:
        error = error.exceptions[0]
    return error if isinstance(error, (*CALL_ERRORS, OSError)) else None


def stdio_connect(command: str, args: list[str], timeout: timedelta) -> Connect:
    """A server started as a subprocess, talking over stdin and stdout. It gets only
    the SDK's safe environment (``PATH``, ``HOME``, ...), not our API key."""
    params = StdioServerParameters(command=command, args=args)

    @asynccontextmanager
    async def connect() -> AsyncGenerator[ClientSession]:
        async with stdio_client(params) as (read, write):
            async with ClientSession(
                read, write, read_timeout_seconds=timeout
            ) as session:
                await session.initialize()
                yield session

    return connect


def in_memory_connect(server: FastMCP, timeout: timedelta) -> Connect:
    """A server in this process, without subprocess or network: for tests."""

    def connect() -> AbstractAsyncContextManager[ClientSession]:
        return create_connected_server_and_client_session(
            server, read_timeout_seconds=timeout
        )

    return connect


@contextmanager
def open_mcp_tools(settings: Settings) -> Generator[McpTools | NoTools]:
    """The configured server's tools, or ``NoTools`` without ``MCP_SERVER_COMMAND``."""
    if settings.mcp_server_command is None:
        yield NoTools()
        return

    timeout = timedelta(seconds=settings.tool_timeout_seconds)
    connect = stdio_connect(
        settings.mcp_server_command, settings.mcp_server_args, timeout
    )

    with open_tools(connect) as tools:
        safe_log.info("MCP server connected, tools: %s", ", ".join(sorted(tools.names)))
        yield tools
