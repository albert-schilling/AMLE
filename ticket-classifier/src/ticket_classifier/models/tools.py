"""Calls to tools from connected services (MCP), made for one ticket."""

from typing import Self

from pydantic import BaseModel, ConfigDict, JsonValue, model_validator


class ToolCall(BaseModel):
    """One tool call and what came back: a result or an error, never both."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    name: str
    """The tool's name as the server publishes it, e.g. ``get_order_status``."""

    arguments: dict[str, JsonValue]
    """What the model passed. Can quote the ticket: never exported."""

    result: dict[str, JsonValue] | None = None
    """The tool's answer. "Not found" is a result too, e.g. ``{"found": false}``."""

    error: str | None = None
    """Why the call failed: raised by the tool, unknown tool, timeout, server gone.
    Can quote data: never exported."""

    @model_validator(mode="after")
    def result_or_error(self) -> Self:
        if (self.result is None) == (self.error is None):
            raise ValueError("a tool call has either a result or an error")
        return self


class ToolUse(BaseModel):
    """What ``use_tools`` looked up for the ticket; empty before it ran, or when no
    server is connected."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    calls: tuple[ToolCall, ...] = ()
    """In the order they were made."""

    @property
    def errors(self) -> int:
        return sum(call.error is not None for call in self.calls)
