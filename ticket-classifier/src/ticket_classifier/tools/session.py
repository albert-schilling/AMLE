"""The session to an MCP server, open for one command.

The MCP client is async, the workflow is sync. The session is opened in a blocking
portal: an event loop in a background thread, kept for the whole command. A stdio
server is a subprocess, so it starts once, not once per call.
"""

from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import (
    AbstractAsyncContextManager,
    ExitStack,
    asynccontextmanager,
    contextmanager,
)
from datetime import timedelta

from anyio.from_thread import start_blocking_portal
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ..config import Settings
from ..observability import get_loggers
from .mcp_tools import CALL_ERRORS, McpTools, NoTools

logger, safe_log = get_loggers(__name__)

Connect = Callable[[], AbstractAsyncContextManager[ClientSession]]
"""Opens an initialized session for the length of an ``async with``."""


class ToolServerUnavailableError(RuntimeError):
    """The configured MCP server could not be started or did not answer."""


@contextmanager
def open_tools(settings: Settings) -> Generator[McpTools | NoTools]:
    """The configured server's tools, or ``NoTools`` without ``MCP_SERVER_COMMAND``."""
    if settings.mcp_server_command is None:
        yield NoTools()
        return

    timeout = timedelta(seconds=settings.tool_timeout_seconds)
    connect = stdio_connect(
        settings.mcp_server_command, settings.mcp_server_args, timeout
    )

    with open_session(connect) as tools:
        safe_log.info("MCP server connected, tools: %s", ", ".join(sorted(tools.names)))
        yield tools


@contextmanager
def open_session(connect: Connect) -> Generator[McpTools]:
    """Open one session for the whole ``with`` block, and close it after. Works with
    any connection: stdio here, in memory in the tests.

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
