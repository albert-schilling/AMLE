"""The tool calls for a ticket: the model picks tools from a connected service, we
run them and send the results back, until it is done or the bound is reached."""

from typing import Protocol

from anthropic.types import (
    MessageParam,
    ToolParam,
    ToolResultBlockParam,
    ToolUseBlock,
)
from pydantic import JsonValue, TypeAdapter

from ..config import get_settings
from ..models import Ticket, ToolCall, ToolUse
from ..observability import get_loggers
from .client import get_client
from .prompts import TOOL_SYSTEM_PROMPT, tool_prompt

logger, safe_log = get_loggers(__name__)

ARGUMENTS = TypeAdapter(dict[str, JsonValue])


class ToolProvider(Protocol):
    """Tools the model may call; ``tools.mcp_tools.McpTools`` reaches an MCP server,
    tests use a fake."""

    def schemas(self) -> list[ToolParam]: ...

    def call(self, name: str, arguments: dict[str, JsonValue]) -> ToolCall: ...


def use_tools(ticket: Ticket, tools: ToolProvider) -> ToolUse:
    """Let the model call the tools the ticket needs, at most ``TOOL_MAX_CALLS``.

    No tools: no model call. A failed or blocked tool is sent back as an error for
    the model to react to, and kept on the ``ToolCall``. The tools' hooks record
    every call. An ``APIError`` is raised: the ticket
    fails like a triage failure.
    """
    schemas = tools.schemas()

    if not schemas:
        return ToolUse()

    settings = get_settings()

    messages: list[MessageParam] = [{"role": "user", "content": tool_prompt(ticket)}]
    calls: list[ToolCall] = []

    while len(calls) < settings.tool_max_calls:
        response = get_client().messages.create(
            model=settings.tool_model_name,
            max_tokens=settings.tool_max_tokens,
            system=TOOL_SYSTEM_PROMPT,
            tools=schemas,
            messages=messages,
        )

        requested = [block for block in response.content if block.type == "tool_use"]

        if response.stop_reason != "tool_use" or not requested:
            # Why the model stopped; can quote the ticket: console only.
            text = " ".join(b.text for b in response.content if b.type == "text")
            logger.debug("Tool calls end (%s): %s", response.stop_reason, text)
            break  # done, refused or cut off: keep what was looked up so far

        # Over the bound: the rest of this turn is not run, and no turn follows.
        requested = requested[: settings.tool_max_calls - len(calls)]

        turn = [run_tool(tools, block) for block in requested]
        calls.extend(turn)

        messages.append({"role": "assistant", "content": response.content})
        messages.append(
            {
                "role": "user",
                "content": [
                    tool_result(block, call)
                    for block, call in zip(requested, turn, strict=True)
                ],
            }
        )

    return ToolUse(calls=tuple(calls))


def run_tool(tools: ToolProvider, block: ToolUseBlock) -> ToolCall:
    """Run one tool the model asked for. Arguments that are not JSON values become
    an error, not a call."""
    try:
        arguments = ARGUMENTS.validate_python(block.input)
    except ValueError:
        return ToolCall(name=block.name, arguments={}, error="invalid arguments")

    return tools.call(block.name, arguments)


def tool_result(block: ToolUseBlock, call: ToolCall) -> ToolResultBlockParam:
    """The answer to one ``tool_use`` block, matched by its id. A blocked call is
    an error for the model: the tool did not run."""

    if call.blocked is not None:
        return {
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": f"Blocked: {call.blocked.reason}",
            "is_error": True,
        }
    if call.error is not None:
        return {
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": call.error,
            "is_error": True,
        }
    return {
        "type": "tool_result",
        "tool_use_id": block.id,
        "content": ARGUMENTS.dump_json(call.result or {}).decode(),
    }
