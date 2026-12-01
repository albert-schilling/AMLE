"""A checkpoint around every tool call: pre-hooks may stop it, post-hooks record it.

A pre-hook returns a ``Block`` to stop the call (the tool never runs) or None to let
it run. Post-hooks see every call, blocked ones too, and change nothing.
"""

from collections.abc import Callable, Mapping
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

    block = first_block(name, arguments, hooks.pre)
    if block is None:
        call = execute()
    else:
        call = ToolCall(name=name, arguments=arguments, blocked=block)

    for post_hook in hooks.post:
        post_hook(call)

    return call


def first_block(
    name: str, arguments: dict[str, JsonValue], pre_hooks: tuple[PreHook, ...]
) -> Block | None:
    """The block of the first pre-hook that stops the call; the rest do not run."""
    for pre_hook in pre_hooks:
        block = pre_hook(name, arguments)
        if block is not None:
            return block
    return None


class Tools(Protocol):
    """The tools being guarded: ``McpTools``, ``NoTools`` or a test fake."""

    def schemas(self) -> list[ToolParam]: ...

    def call(self, name: str, arguments: dict[str, JsonValue]) -> ToolCall: ...


class HookedTools:
    """Tools whose every call passes the hooks. A hidden tool is not offered, and a
    call to it is an unknown tool, even if the server has it. ``filled`` names, per
    tool, the arguments our code sets: the model is offered the tool without them.
    """

    def __init__(
        self,
        tools: Tools,
        hooks: Hooks,
        hidden: frozenset[str] = frozenset(),
        filled: Mapping[str, frozenset[str]] | None = None,
    ) -> None:
        self.tools = tools
        self.hooks = hooks
        self.hidden = hidden
        self.filled = filled or {}

    def schemas(self) -> list[ToolParam]:
        return [
            without_arguments(tool, self.filled.get(tool["name"], frozenset()))
            for tool in self.tools.schemas()
            if tool["name"] not in self.hidden
        ]

    def call(self, name: str, arguments: dict[str, JsonValue]) -> ToolCall:
        if name in self.hidden:
            return ToolCall(
                name=name, arguments=arguments, error=f"Unknown tool: {name}"
            )
        return run_hooked(
            name, arguments, lambda: self.tools.call(name, arguments), self.hooks
        )


def without_arguments(tool: ToolParam, names: frozenset[str]) -> ToolParam:
    """The tool's schema without the named arguments: not offered, not required."""

    if not names:
        return tool

    schema = dict(tool["input_schema"])

    properties = schema.get("properties")
    if isinstance(properties, dict):
        schema["properties"] = {
            key: value for key, value in properties.items() if key not in names
        }

    required = schema.get("required")
    if isinstance(required, list):
        schema["required"] = [key for key in required if key not in names]

    return {**tool, "input_schema": schema}


def audit_hook(record: Callable[[dict[str, Any]], None]) -> PostHook:
    """Records every call with its outcome, blocked ones too. The entry can quote
    data (order ids, amounts): give it a sink that stays on the console."""

    def hook(call: ToolCall) -> None:
        record(
            {"event": "tool call", **call.model_dump(mode="json", exclude_none=True)}
        )

    return hook
