"""The week's pieces in one run: the real graph, the real order server with its
ledger, the refund guard and the audit. Only the models are faked, nothing leaves
the process."""

import logging
from typing import Any

import pytest
from helpers import GraphRun, done, make_context, tool_turn

from ticket_classifier.models import HumanAnswer, TicketClassification
from ticket_classifier.tools.mcp_tools import McpTools

APPROVE_REFUND: HumanAnswer = {"approved": False, "note": "", "refund_approved": True}
DECLINE_REFUND: HumanAnswer = {"approved": False, "note": ""}


@pytest.fixture
def run(triage, knowledge, order_server, refunds_enabled, tool_api, caplog):
    """One graph on the real order server. The model looks up ORD-1, then asks to
    refund 20 of its 50 euros."""

    tool_api.side_effect = [
        tool_turn(("get_order_status", {"order_id": "ORD-1"})),
        tool_turn(("issue_refund", {"order_id": "ORD-1", "amount": 20.0})),
        done(),
    ]
    caplog.set_level(logging.INFO, logger="ticket_classifier")

    return GraphRun(make_context(knowledge, tools=order_server))


def refunded(order_server: McpTools) -> float:
    """What the ledger paid back on ORD-1."""

    result = order_server.call("get_order_status", {"order_id": "ORD-1"}).result
    assert result is not None

    return float(str(result["refunded"]))


def audit(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    """The audit entries of the run: every tool call, blocked ones too."""

    return [
        record.args
        for record in caplog.records
        if record.msg == "[custom] %s"
        and isinstance(record.args, dict)
        and record.args.get("event") == "tool call"
    ]


def test_a_refund_is_looked_up_blocked_and_waits_for_review(
    run, order_server, make_ticket, caplog
):
    result = run(make_ticket(id="T-1"))

    assert result is None  # paused for review
    (refund,) = run.review_request("T-1")["refunds"]
    assert (refund.order_id, refund.amount, refund.amount_paid) == ("ORD-1", 20.0, 50.0)
    assert [(e["name"], "blocked" in e) for e in audit(caplog)] == [
        ("get_order_status", False),
        ("issue_refund", True),
    ]
    assert refunded(order_server) == 0.0


def test_an_approved_refund_is_paid_once(run, order_server, make_ticket, caplog):
    run(make_ticket(id="T-1"))

    result = run.resume("T-1", APPROVE_REFUND)

    assert result is not None
    assert [call.result["status"] for call in result["refunds"] if call.result] == [
        "refunded"
    ]
    assert audit(caplog)[-1]["arguments"]["request_id"] == "T-1:ORD-1:20.00"
    assert refunded(order_server) == 20.0


def test_the_same_ticket_approved_again_after_lost_runs_pays_nothing_more(
    run, order_server, tool_api, make_ticket
):
    run(make_ticket(id="T-1"))
    run.resume("T-1", APPROVE_REFUND)
    tool_api.side_effect = [
        tool_turn(("issue_refund", {"order_id": "ORD-1", "amount": 20.0})),
        done(),
    ]
    fresh = GraphRun(run.context)  # saved runs lost, e.g. after make reset
    fresh(make_ticket(id="T-1"))

    result = fresh.resume("T-1", APPROVE_REFUND)

    assert result is not None
    assert [call.result["status"] for call in result["refunds"] if call.result] == [
        "skipped"
    ]
    assert refunded(order_server) == 20.0


def test_a_declined_refund_is_not_paid_and_the_reply_goes_out(
    run, order_server, make_ticket
):
    run(make_ticket(id="T-1"))

    result = run.resume("T-1", DECLINE_REFUND)

    assert result is not None
    assert result["reply"].text
    assert refunded(order_server) == 0.0


# A refund the model did not request, entered by the reviewer


@pytest.fixture
def run_without_request(
    triage, knowledge, order_server, refunds_enabled, tool_api, caplog
):
    """The model only looks up ORD-1; triage sees that the customer wants money
    back, so the ticket goes to review with nothing to approve."""

    triage.outcomes["Please refund me"] = TicketClassification(
        category="billing", priority="low", asks_for_refund=True
    )
    tool_api.side_effect = [
        tool_turn(("get_order_status", {"order_id": "ORD-1"})),
        done(),
    ]
    caplog.set_level(logging.INFO, logger="ticket_classifier")

    return GraphRun(make_context(knowledge, tools=order_server))


def test_the_reviewer_can_enter_a_refund_the_model_did_not_request(
    run_without_request, order_server, make_ticket
):
    run_without_request(make_ticket(id="T-1", text="Please refund me"))
    request = run_without_request.review_request("T-1")
    assert request["refunds"] == []
    assert "refund" in request["answer_format"]

    result = run_without_request.resume(
        "T-1", {**DECLINE_REFUND, "refund": {"order_id": "ORD-1", "amount": 30.0}}
    )

    assert result is not None
    assert [call.result["status"] for call in result["refunds"] if call.result] == [
        "refunded"
    ]
    assert refunded(order_server) == 30.0


@pytest.mark.parametrize(
    "refund",
    [{"order_id": "ORD-9", "amount": 10.0}, {"order_id": "ORD-1", "amount": 60.0}],
    ids=["another customer's order", "more than was paid"],
)
def test_an_entered_refund_is_checked_like_a_requested_one(
    run_without_request, order_server, make_ticket, refund
):
    run_without_request(make_ticket(id="T-1", text="Please refund me"))

    result = run_without_request.resume("T-1", {**DECLINE_REFUND, "refund": refund})

    assert result is not None
    (call,) = result["refunds"]
    assert call.blocked is not None and "refused" in call.blocked.reason
    assert refunded(order_server) == 0.0
