"""The hook mechanism around tool calls: pre-hooks veto, post-hooks record."""

from collections.abc import Callable

from helpers import FakeTools
from pydantic import JsonValue

from ticket_classifier.models import Block, ToolCall
from ticket_classifier.tools import HookedTools, Hooks, audit_hook, run_hooked
from ticket_classifier.tools.hooks import PreHook

RESULT = {"found": True}


def executed(calls: list[str]) -> Callable[[], ToolCall]:
    """A tool that records that it ran."""

    def execute() -> ToolCall:
        calls.append("ran")
        return ToolCall(name="t", arguments={}, result=RESULT)

    return execute


def block_all(reason: str) -> PreHook:
    """A pre-hook that blocks every call."""

    def block(name: str, arguments: dict[str, JsonValue]) -> Block:
        return Block(reason=reason)

    return block


def test_without_hooks_the_tool_runs():
    ran: list[str] = []

    call = run_hooked("t", {}, executed(ran), Hooks())

    assert call.result == RESULT
    assert ran == ["ran"]


def test_a_pre_hook_that_blocks_stops_the_tool():
    ran: list[str] = []
    hooks = Hooks(pre=(lambda name, arguments: None, block_all("no")))

    call = run_hooked("t", {"a": 1}, executed(ran), hooks)

    assert call == ToolCall(name="t", arguments={"a": 1}, blocked=Block(reason="no"))
    assert ran == []


def test_the_first_block_wins():
    hooks = Hooks(pre=(block_all("first"), block_all("second")))

    call = run_hooked("t", {}, executed([]), hooks)

    assert call.blocked == Block(reason="first")


def test_post_hooks_see_every_call_blocked_or_not():
    seen: list[ToolCall] = []
    record = seen.append

    allowed = run_hooked("t", {}, executed([]), Hooks(post=(record,)))
    blocked = run_hooked(
        "t", {}, executed([]), Hooks(pre=(block_all("no"),), post=(record,))
    )

    assert seen == [allowed, blocked]


def test_the_audit_records_the_outcome_and_changes_nothing():
    entries: list[dict] = []
    hooks = Hooks(pre=(block_all("no"),), post=(audit_hook(entries.append),))

    call = run_hooked("issue_refund", {"amount": 5}, executed([]), hooks)

    assert call.blocked == Block(reason="no")
    assert entries == [
        {
            "event": "tool call",
            "name": "issue_refund",
            "arguments": {"amount": 5},
            "blocked": {"reason": "no"},
        }
    ]


def test_hooked_tools_pass_every_call_through_the_hooks():
    tools = FakeTools(get_order_status=RESULT)
    hooked = HookedTools(tools, Hooks(pre=(block_all("no"),)))

    call = hooked.call("get_order_status", {})

    assert call.blocked == Block(reason="no")
    assert tools.calls == []


def test_a_hidden_tool_is_neither_offered_nor_called():
    tools = FakeTools(get_order_status=RESULT, issue_refund=RESULT)
    hooked = HookedTools(tools, Hooks(), hidden=frozenset({"issue_refund"}))

    call = hooked.call("issue_refund", {"order_id": "ORD-1", "amount": 5})

    assert [tool["name"] for tool in hooked.schemas()] == ["get_order_status"]
    assert call.error == "Unknown tool: issue_refund"
    assert tools.calls == []
