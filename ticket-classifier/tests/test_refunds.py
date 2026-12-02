"""Refunds: the guard, the order server's ledger, and the graph. No model call, no
subprocess: the server runs in memory, the model is scripted."""

import importlib.util
import json
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
from helpers import FakeTools, done, in_memory_connect, make_context, tool_turn
from langgraph.checkpoint.memory import InMemorySaver

from ticket_classifier.config import get_settings
from ticket_classifier.models import Block, Customer, RefundRequest, ToolCall
from ticket_classifier.nodes.issue_refunds import refund_outcome
from ticket_classifier.tools import guarded_tools, refund_guard
from ticket_classifier.tools.session import open_session
from ticket_classifier.workflow.checkpoint import thread_config
from ticket_classifier.workflow.graph import build_workflow
from ticket_classifier.workflow.runner import resume_ticket, run_ticket

SERVER_PATH = Path(__file__).parent.parent / "services" / "order_status_server.py"

ALICE = Customer(
    id="1001",
    first_name="Alice",
    last_name="Smith",
    email="alice@example.com",
    account_age_days=430,
    past_refunds_90d=2,
    plan="pro",
    products=["Wendel"],
)
ORDERS = {
    "ORD-1": {"customer_id": "1001", "amount_paid": 50.0, "status": "delivered"},
    "ORD-2": {"customer_id": "1001", "amount_paid": 900.0, "status": "delivered"},
    "ORD-9": {"customer_id": "2002", "amount_paid": 50.0, "status": "delivered"},
}


def look_up(order_id: str, refunded: float = 0.0):
    record = ORDERS.get(order_id)
    if record is None:
        return {"found": False}

    return {"found": True, **record, "refunded": refunded}


def guard(customer=ALICE, approved=()):
    return refund_guard(customer, look_up, approved)


def refund(order_id="ORD-1", amount=20.0, request_id=None):
    """The arguments of an issue_refund call; the model sends no request id."""
    arguments = {"order_id": order_id, "amount": amount}
    if request_id is not None:
        arguments["request_id"] = request_id

    return arguments


@pytest.fixture
def refunds_enabled(monkeypatch):
    monkeypatch.setenv("REFUNDS_ENABLED", "true")
    get_settings.cache_clear()


# The guard


def test_other_tools_pass_untouched():
    assert guard()("get_order_status", {"order_id": "ORD-1"}) is None
    assert guard(customer=None)("search", {"amount": "not a number"}) is None


def test_a_valid_refund_waits_for_approval():
    block = guard()("issue_refund", refund())

    assert block is not None
    assert block.refund == RefundRequest(
        order_id="ORD-1",
        amount=20.0,
        amount_paid=50.0,
        refunded_before=0.0,
        approver="support_lead",
        reason="20.00 euros is below 500 euros",
    )
    assert "waits for a person's approval" in block.reason


def test_a_large_refund_names_the_billing_manager():
    block = guard()("issue_refund", refund("ORD-2", 600.0))

    assert block is not None and block.refund is not None
    assert block.refund.approver == "billing_manager"


def test_the_approved_refund_passes():
    approved = guard()("issue_refund", refund()).refund

    assert guard(approved=(approved,))("issue_refund", refund()) is None
    # Approval is for this refund only: another amount waits again.
    assert guard(approved=(approved,))("issue_refund", refund(amount=30.0))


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


def test_an_earlier_refund_lowers_what_is_left_and_is_shown():
    guard = refund_guard(ALICE, lambda order_id: look_up(order_id, refunded=40.0))

    too_much = guard("issue_refund", refund(amount=20.0))
    fits = guard("issue_refund", refund(amount=10.0))

    assert too_much is not None and "10.00 euros left of the 50.00" in too_much.reason
    assert fits is not None and fits.refund is not None
    assert fits.refund.refunded_before == 40.0


def test_a_failed_order_lookup_refuses_the_refund():
    block = refund_guard(ALICE, lambda order_id: None)("issue_refund", refund())

    assert block is not None and block.refund is None


def test_refunds_are_hidden_unless_enabled(monkeypatch):
    tools = FakeTools(get_order_status=look_up("ORD-1"), issue_refund={"ok": True})

    hidden = guarded_tools(tools, ALICE, lambda entry: None)
    monkeypatch.setenv("REFUNDS_ENABLED", "true")
    get_settings.cache_clear()
    offered = guarded_tools(tools, ALICE, lambda entry: None)

    assert [tool["name"] for tool in hidden.schemas()] == ["get_order_status"]
    assert [tool["name"] for tool in offered.schemas()] == [
        "get_order_status",
        "issue_refund",
    ]


# The order server and its ledger


def load_server_module():
    spec = importlib.util.spec_from_file_location("order_server", SERVER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def server_tools():
    """The real order server in memory, with its ledger in memory."""
    module = load_server_module()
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


def test_the_exercise_arc_guard_ledger_and_audit(server_tools, refunds_enabled):
    """Small and large refunds: blocked, then approved and paid; the same refund
    again: skipped. The audit has every call."""
    audit: list[dict] = []

    def tools(approved=()):
        return guarded_tools(server_tools, ALICE, audit.append, approved)

    small = tools().call("issue_refund", refund())
    large = tools().call("issue_refund", refund("ORD-2", 600.0))
    assert small.blocked is not None and large.blocked is not None

    approved = (small.blocked.refund, large.blocked.refund)
    paid_small = tools(approved).call("issue_refund", refund(request_id="T-1:a"))
    paid_large = tools(approved).call(
        "issue_refund", refund("ORD-2", 600.0, request_id="T-1:b")
    )
    again = tools(approved).call("issue_refund", refund(request_id="T-1:a"))

    assert [call.result["status"] for call in (paid_small, paid_large, again)] == [
        "refunded",
        "refunded",
        "skipped",
    ]
    assert [("blocked" in entry, "result" in entry) for entry in audit] == [
        (True, False),
        (True, False),
        (False, True),
        (False, True),
        (False, True),
    ]


# The graph


@pytest.fixture
def refund_tools(tools):
    """The fake order server with a refund tool; records the calls."""
    tools.answers["get_order_status"] = look_up("ORD-1")
    tools.answers["issue_refund"] = {"status": "refunded"}
    return tools


@pytest.fixture
def run(triage, knowledge, refund_tools, refunds_enabled, tool_api):
    """Run a ticket whose model asks for one refund of ORD-1."""
    tool_api.side_effect = [tool_turn(("issue_refund", refund())), done()]
    workflow = build_workflow(InMemorySaver())
    context = make_context(knowledge, tools=refund_tools)

    def _run(make_ticket):
        return run_ticket(
            workflow, context, make_ticket(id="T-1", text="Refund 20 for ORD-1")
        )

    _run.workflow = workflow
    _run.context = context
    return _run


def refund_calls(tools):
    return [args for name, args in tools.calls if name == "issue_refund"]


def test_a_refund_pauses_even_a_low_priority_ticket(run, refund_tools, make_ticket):
    assert run(make_ticket) is None  # LOW by default, paused for the refund

    request = run.workflow.get_state(thread_config("T-1")).interrupts[0].value
    assert [r.order_id for r in request["refunds"]] == ["ORD-1"]
    assert request["answer_format"]["refund_approved"] == "bool"
    assert refund_calls(refund_tools) == []  # nothing paid before the review


def test_an_approved_refund_is_paid_once(run, refund_tools, make_ticket):
    run(make_ticket)

    result = resume_ticket(
        run.workflow,
        run.context,
        "T-1",
        {"approved": False, "note": "", "refund_approved": True},
    )

    assert refund_calls(refund_tools) == [refund(request_id="T-1:ORD-1:20.00")]
    assert [call.result for call in result["refunds"]] == [{"status": "refunded"}]
    assert not result["escalation"].escalated


def test_a_declined_refund_is_not_paid(run, refund_tools, make_ticket):
    run(make_ticket)

    result = resume_ticket(
        run.workflow, run.context, "T-1", {"approved": True, "note": "I take it"}
    )

    assert refund_calls(refund_tools) == []
    assert "refunds" not in result
    assert result["escalation"].escalated


def test_without_refunds_enabled_the_model_is_not_offered_the_tool(
    triage, knowledge, refund_tools, tool_api, make_ticket
):
    tool_api.side_effect = [done()]

    run_ticket(
        build_workflow(InMemorySaver()),
        make_context(knowledge, tools=refund_tools),
        make_ticket(),
    )

    offered = [tool["name"] for tool in tool_api.call_args.kwargs["tools"]]
    assert offered == ["get_order_status"]


def test_the_fixture_orders_name_owner_and_amount():
    orders = json.loads(
        (SERVER_PATH.parent.parent / "fixtures/orders.json").read_text()
    )

    assert all(
        {"customer_id", "amount_paid"} <= set(order) for order in orders.values()
    )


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
def test_a_skipped_refund_is_not_counted_as_paid(outcome, expected):
    call = ToolCall(name="issue_refund", arguments=refund(), **outcome)

    assert refund_outcome(call) == expected


def test_the_model_is_not_offered_the_request_id(refund_tools, refunds_enabled):
    refund_tools.answers["issue_refund"] = {"status": "refunded"}
    refund_tools.schemas = lambda: [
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

    (offered,) = guarded_tools(refund_tools, ALICE, lambda entry: None).schemas()

    assert set(offered["input_schema"]["properties"]) == {"order_id", "amount"}
    assert offered["input_schema"]["required"] == ["order_id", "amount"]
