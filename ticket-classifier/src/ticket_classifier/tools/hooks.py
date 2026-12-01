"""A checkpoint around every tool call: pre-hooks may stop it, post-hooks record it.

A pre-hook returns a ``Block`` to stop the call (the tool never runs) or None to let
it run. Post-hooks see every call, blocked ones too, and change nothing.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from anthropic.types import ToolParam
from pydantic import JsonValue

from ..models import Block, ToolCall


class PreHook(Protocol):
    def __call__(self, name: str, arguments: dict[str, JsonValue]) -> Block | None: ...


class PostHook(Protocol):
    def __call__(self, call: ToolCall) -> None: ...


@dataclass(frozen=True)
class Hooks:
    pre: tuple[PreHook, ...] = ()
    """Run in order; the first block wins."""

    post: tuple[PostHook, ...] = ()


def run_hooked(
    name: str,
    arguments: dict[str, JsonValue],
    execute: Callable[[], ToolCall],
    hooks: Hooks,
) -> ToolCall:
    """Run the pre-hooks, then the tool unless one blocked it, then the post-hooks
    on whatever came out."""
    call = None
    for pre_hook in hooks.pre:
        block = pre_hook(name, arguments)
        if block is not None:
            call = ToolCall(name=name, arguments=arguments, blocked=block)
            break

    if call is None:
        call = execute()

    for post_hook in hooks.post:
        post_hook(call)
    return call


class Tools(Protocol):
    """The tools being guarded: ``McpTools``, ``NoTools`` or a test fake."""

    def schemas(self) -> list[ToolParam]: ...

    def call(self, name: str, arguments: dict[str, JsonValue]) -> ToolCall: ...


class HookedTools:
    """Tools whose every call passes the hooks. A hidden tool is not offered, and a
    call to it is an unknown tool, even if the server has it."""

    def __init__(
        self, tools: Tools, hooks: Hooks, hidden: frozenset[str] = frozenset()
    ) -> None:
        self.tools = tools
        self.hooks = hooks
        self.hidden = hidden

    def schemas(self) -> list[ToolParam]:
        return [
            tool for tool in self.tools.schemas() if tool["name"] not in self.hidden
        ]

    def call(self, name: str, arguments: dict[str, JsonValue]) -> ToolCall:
        if name in self.hidden:
            return ToolCall(
                name=name, arguments=arguments, error=f"Unknown tool: {name}"
            )
        return run_hooked(
            name, arguments, lambda: self.tools.call(name, arguments), self.hooks
        )


def audit_hook(record: Callable[[dict[str, Any]], None]) -> PostHook:
    """Records every call with its outcome, blocked ones too. The entry can quote
    data (order ids, amounts): give it a sink that stays on the console."""

    def hook(call: ToolCall) -> None:
        record(
            {"event": "tool call", **call.model_dump(mode="json", exclude_none=True)}
        )

    return hook
