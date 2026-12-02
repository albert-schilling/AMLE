"""Refunds: the guard, the order server's ledger, and the graph. No model call, no
subprocess: the server runs in memory, the model is scripted."""

import importlib.util
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
from anthropic.types import Message
from helpers import (
    ALICE,
    FakeTools,
    GraphRun,
    done,
    in_memory_connect,
    make_context,
    tool_turn,
)
from pydantic import JsonValue

from ticket_classifier.config import get_settings
from ticket_classifier.llm import use_tools
from ticket_classifier.models import Block, Customer, RefundRequest, ToolCall
from ticket_classifier.nodes.issue_refunds import refund_outcome
from ticket_classifier.tools import guarded_tools, refund_guard
from ticket_classifier.tools.hooks import PreHook
from ticket_classifier.tools.session import open_session

SERVER_PATH = Path(__file__).parent.parent / "services" / "order_status_server.py"

ORDERS = {
    "ORD-1": {"customer_id": "1001", "amount_paid": 50.0, "status": "delivered"},
    "ORD-2": {"customer_id": "1001", "amount_paid": 900.0, "status": "delivered"},
    "ORD-9": {"customer_id": "2002", "amount_paid": 50.0, "status": "delivered"},
}


def look_up(order_id: str, refunded: float = 0.0) -> dict[str, JsonValue]:
    """The order server's answer for an order, with ``refunded`` paid back before."""
    record = ORDERS.get(order_id)
    if record is None:
        return {"found": False}

    return {"found": True, **record, "refunded": refunded}


def guard(
    customer: Customer | None = ALICE, approved: tuple[RefundRequest, ...] = ()
) -> PreHook:
    return refund_guard(customer, look_up, approved)


def refund(
    order_id: str = "ORD-1", amount: float = 20.0, request_id: str | None = None
) -> dict[str, JsonValue]:
    """The arguments of an issue_refund call; the model sends no request id."""
    arguments: dict[str, JsonValue] = {"order_id": order_id, "amount": amount}
    if request_id is not None:
        arguments["request_id"] = request_id

    return arguments


def model_asks(*refunds: dict[str, JsonValue]) -> list[Message]:
    """The model's turns: these refunds in one turn, then done."""
    return [tool_turn(*(("issue_refund", arguments) for arguments in refunds)), done()]


@pytest.fixture
def refunds_enabled(monkeypatch):
    monkeypatch.setenv("REFUNDS_ENABLED", "true")
    get_settings.cache_clear()


# The guard


def test_other_tools_pass_untouched():
    assert guard()("get_order_status", {"order_id": "ORD-1"}) is None
    assert guard(customer=None)("search", {"amount": "not a number"}) is None


@pytest.mark.parametrize(
    ("arguments", "amount_paid", "approver"),
    [
        (refund("ORD-1", 20.0), 50.0, "support_lead"),
        (refund("ORD-2", 600.0), 900.0, "billing_manager"),
    ],
)
def test_a_valid_refund_waits_for_its_approver(arguments, amount_paid, approver):
    block = guard()("issue_refund", arguments)

    assert block is not None and block.refund is not None
    assert block.refund.model_dump(exclude={"reason"}) == {
        **arguments,
        "amount_paid": amount_paid,
        "refunded_before": 0.0,
        "approver": approver,
    }
    assert "waits for a person's approval" in block.reason


def test_the_approved_refund_passes():
    approved = guard()("issue_refund", refund()).refund

    assert guard(approved=(approved,))("issue_refund", refund()) is None


def test_an_approval_does_not_cover_another_amount():
    approved = guard()("issue_refund", refund(amount=20.0)).refund

    block = guard(approved=(approved,))("issue_refund", refund(amount=30.0))

    assert block is not None and block.refund is not None
    assert block.refund.amount == 30.0


@pytest.mark.parametrize(
    ("customer", "arguments", "why"),
    [
        (ALICE, {"order_id": "ORD-1"}, "needs an order id and a positive amount"),
        (ALICE, refund(amount=-5.0), "needs an order id and a positive amount"),
        (None, refund(), "no known customer"),
        (ALICE, refund("ORD-404"), "order was not found for this customer"),
        (ALICE, refund("ORD-9"), "order was not found for this customer"),
        (ALICE, refund(amount=50.01), "more than the 50.00 euros left"),
    ],
)
def test_an_invalid_refund_is_refused_with_nothing_to_approve(customer, arguments, why):
    block = guard(customer)("issue_refund", arguments)

    assert block is not None
    assert why in block.reason
    assert block.refund is None


def test_an_earlier_refund_lowers_what_is_left():
    guard = refund_guard(ALICE, lambda order_id: look_up(order_id, refunded=40.0))

    block = guard("issue_refund", refund(amount=20.0))

    assert block is not None and block.refund is None
    assert "10.00 euros left of the 50.00" in block.reason


def test_an_earlier_refund_is_shown_to_the_reviewer():
    guard = refund_guard(ALICE, lambda order_id: look_up(order_id, refunded=40.0))

    block = guard("issue_refund", refund(amount=10.0))

    assert block is not None and block.refund is not None
    assert block.refund.refunded_before == 40.0


def test_a_failed_order_lookup_refuses_the_refund():
    block = refund_guard(ALICE, lambda order_id: None)("issue_refund", refund())

    assert block is not None and block.refund is None


def test_the_model_is_not_offered_the_request_id(refunds_enabled):
    tools = FakeTools(
        schemas=[
            {
                "name": "issue_refund",
                "description": "refund",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "order_id": {"type": "string"},
                        "amount": {"type": "number"},
                        "request_id": {"type": "string"},
                    },
                    "required": ["order_id", "amount", "request_id"],
                },
            }
        ]
    )

    (offered,) = guarded_tools(tools, ALICE, lambda entry: None).schemas()

    assert set(offered["input_schema"]["properties"]) == {"order_id", "amount"}
    assert offered["input_schema"]["required"] == ["order_id", "amount"]


def test_a_blocked_call_reaches_the_model_as_an_error(
    tool_api, refunds_enabled, make_ticket
):
    tools = FakeTools(get_order_status=look_up("ORD-1"), issue_refund={"ok": True})
    tool_api.side_effect = model_asks(refund())

    tool_use = use_tools(make_ticket(), guarded_tools(tools, ALICE, lambda e: None))

    (blocked,) = tool_use.calls
    assert blocked.blocked is not None
    (result,) = tool_api.call_args_list[1].kwargs["messages"][-1]["content"]
    assert result == {
        "type": "tool_result",
        "tool_use_id": "toolu_0",
        "content": f"Blocked: {blocked.blocked.reason}",
        "is_error": True,
    }


# The order server and its ledger


@pytest.fixture
def server_tools():
    """The real order server in memory, with its ledger in memory."""
    spec = importlib.util.spec_from_file_location("order_server", SERVER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    server = module.build_server(
        # The in-memory server runs in the portal's thread.
        ORDERS,
        sqlite3.connect(":memory:", check_same_thread=False),
    )
    with open_session(in_memory_connect(server, timedelta(seconds=5))) as tools:
        yield tools


def test_the_server_returns_owner_amount_paid_and_refunded(server_tools):
    server_tools.call("issue_refund", refund(amount=15.0, request_id="T-1"))

    result = server_tools.call("get_order_status", {"order_id": "ORD-1"}).result

    assert result is not None
    assert (result["customer_id"], result["amount_paid"]) == ("1001", 50.0)
    assert result["refunded"] == 15.0


def test_the_server_pays_once_per_request_id(server_tools):
    first = server_tools.call("issue_refund", refund(request_id="T-1"))
    again = server_tools.call("issue_refund", refund(request_id="T-1"))
    # Another ticket, the same order and amount: a second refund, if enough is left.
    other = server_tools.call("issue_refund", refund(request_id="T-2"))

    assert first.result is not None and first.result["status"] == "refunded"
    assert again.result is not None and again.result["status"] == "skipped"
    assert other.result is not None and other.result["status"] == "refunded"


def test_the_server_needs_a_request_id(server_tools):
    assert server_tools.call("issue_refund", refund()).error is not None


def test_the_server_refuses_more_than_is_left(server_tools):
    server_tools.call("issue_refund", refund(amount=40.0, request_id="T-1"))

    call = server_tools.call("issue_refund", refund(amount=20.0, request_id="T-2"))

    assert call.error is not None and "more than the 10.00 left" in call.error


def test_the_server_reports_an_unknown_order(server_tools):
    call = server_tools.call("issue_refund", refund("ORD-404", request_id="T-1"))

    assert call.result == {"found": False, "order_id": "ORD-404"}


@pytest.mark.parametrize(
    "arguments", [refund("ORD-1", 20.0), refund("ORD-2", 600.0)], ids=["small", "large"]
)
def test_a_blocked_refund_is_paid_once_approved(
    server_tools, refunds_enabled, arguments
):
    request = guard()("issue_refund", arguments).refund
    approved = guarded_tools(server_tools, ALICE, lambda e: None, (request,))

    paid = approved.call("issue_refund", {**arguments, "request_id": "T-1"})

    assert paid.result is not None and paid.result["status"] == "refunded"


def test_the_audit_records_blocked_and_paid_calls(server_tools, refunds_enabled):
    audit: list[dict] = []
    blocked = guarded_tools(server_tools, ALICE, audit.append).call(
        "issue_refund", refund()
    )
    assert blocked.blocked is not None and blocked.blocked.refund is not None
    approved = guarded_tools(
        server_tools, ALICE, audit.append, (blocked.blocked.refund,)
    )

    approved.call("issue_refund", refund(request_id="T-1"))

    assert ["blocked" in entry for entry in audit] == [True, False]
    assert audit[1]["result"]["status"] == "refunded"


# The graph


@pytest.fixture
def refund_tools(tools):
    """The fake order server with a refund tool; records the calls."""
    tools.answers["get_order_status"] = look_up("ORD-1")
    tools.answers["issue_refund"] = {"status": "refunded"}
    return tools


@pytest.fixture
def run(triage, knowledge, refund_tools, refunds_enabled, tool_api):
    """Runs tickets on one graph with the refund tools. Each test scripts the refunds
    the model asks for on ``tool_api``."""
    return GraphRun(make_context(knowledge, tools=refund_tools))


def refund_calls(tools: FakeTools) -> list[dict[str, JsonValue]]:
    """The arguments of each issue_refund call that reached the order server."""
    return [arguments for name, arguments in tools.calls if name == "issue_refund"]


APPROVE_REFUND = {"approved": False, "note": "", "refund_approved": True}


def test_a_refund_pauses_even_a_low_priority_ticket(
    run, refund_tools, tool_api, make_ticket
):
    tool_api.side_effect = model_asks(refund("ORD-1", 20.0))

    result = run(make_ticket(id="T-1"))  # LOW by default

    assert result is None
    request = run.review_request("T-1")
    assert [r.order_id for r in request["refunds"]] == ["ORD-1"]
    assert request["answer_format"]["refund_approved"] == "bool"
    assert refund_calls(refund_tools) == []  # nothing paid before the review


def test_an_approved_refund_is_paid_once(run, refund_tools, tool_api, make_ticket):
    tool_api.side_effect = model_asks(refund("ORD-1", 20.0))
    run(make_ticket(id="T-1"))

    result = run.resume("T-1", APPROVE_REFUND)

    assert refund_calls(refund_tools) == [refund(request_id="T-1:ORD-1:20.00")]
    assert [call.result for call in result["refunds"]] == [{"status": "refunded"}]
    assert not result["escalation"].escalated


def test_the_same_refund_asked_twice_is_reviewed_and_paid_once(
    run, refund_tools, tool_api, make_ticket
):
    tool_api.side_effect = model_asks(refund("ORD-1", 20.0), refund("ORD-1", 20.0))
    run(make_ticket(id="T-1"))
    request = run.review_request("T-1")

    run.resume("T-1", APPROVE_REFUND)

    assert len(request["refunds"]) == 1
    assert refund_calls(refund_tools) == [refund(request_id="T-1:ORD-1:20.00")]


def test_a_refund_that_no_longer_fits_at_the_answer_is_not_paid(
    run, refund_tools, tool_api, make_ticket
):
    tool_api.side_effect = model_asks(refund("ORD-1", 20.0))
    run(make_ticket(id="T-1"))
    # Paid back elsewhere while the ticket waited: 10.00 left.
    refund_tools.answers["get_order_status"] = look_up("ORD-1", refunded=40.0)

    result = run.resume("T-1", APPROVE_REFUND)

    assert refund_calls(refund_tools) == []
    assert [refund_outcome(call) for call in result["refunds"]] == ["not paid"]


@pytest.mark.parametrize(
    "answer",
    [
        {"approved": True, "note": "I take it"},
        {"approved": True, "note": "I take it", "refund_approved": False},
    ],
    ids=["no refund answer", "refund declined"],
)
def test_a_declined_refund_is_not_paid(
    run, refund_tools, tool_api, make_ticket, answer
):
    tool_api.side_effect = model_asks(refund("ORD-1", 20.0))
    run(make_ticket(id="T-1"))

    result = run.resume("T-1", answer)

    assert refund_calls(refund_tools) == []
    assert "refunds" not in result
    assert result["escalation"].escalated


@pytest.mark.parametrize(
    ("enabled", "offered"),
    [
        ("false", ["get_order_status"]),
        ("true", ["get_order_status", "issue_refund"]),
    ],
)
def test_the_model_is_offered_refunds_only_when_enabled(
    triage,
    knowledge,
    refund_tools,
    tool_api,
    make_ticket,
    monkeypatch,
    enabled,
    offered,
):
    monkeypatch.setenv("REFUNDS_ENABLED", enabled)
    get_settings.cache_clear()
    tool_api.side_effect = [done()]

    GraphRun(make_context(knowledge, tools=refund_tools))(make_ticket())

    assert [tool["name"] for tool in tool_api.call_args.kwargs["tools"]] == offered


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        ({"result": {"status": "refunded"}}, "refunded"),
        ({"result": {"status": "skipped"}}, "skipped"),
        ({"result": {"found": False}}, "not paid"),
        ({"error": "more than is left"}, "not paid"),
        ({"blocked": Block(reason="Refund refused")}, "not paid"),
    ],
)
def test_refund_outcome_is_refunded_skipped_or_not_paid(outcome, expected):
    call = ToolCall(name="issue_refund", arguments=refund(), **outcome)

    assert refund_outcome(call) == expected
