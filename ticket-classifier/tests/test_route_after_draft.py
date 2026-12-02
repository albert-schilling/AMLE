import pytest

from ticket_classifier.models import (
    Block,
    Priority,
    RefundRequest,
    TicketClassification,
    TicketState,
    ToolCall,
    ToolUse,
)
from ticket_classifier.nodes import route_after_draft
from ticket_classifier.nodes.names import MARK_HANDLED, WRITE_PENDING_MEMORY

REFUND = RefundRequest(
    order_id="ORD-1",
    amount=20.0,
    amount_paid=50.0,
    refunded_before=0.0,
    approver="support_lead",
    reason="below 500 euros",
)


NOTHING_LOOKED_UP = ToolUse()


def state_with(
    priority: Priority,
    tool_use: ToolUse = NOTHING_LOOKED_UP,
    asks_for_refund: bool = False,
) -> TicketState:
    return {
        "classification": TicketClassification(
            category="billing", priority=priority, asks_for_refund=asks_for_refund
        ),
        "tool_use": tool_use,
    }


BLOCKED_REFUND = ToolCall(
    name="issue_refund",
    arguments={"order_id": "ORD-1", "amount": 20.0},
    blocked=Block(reason="waits for approval", refund=REFUND),
)


@pytest.mark.parametrize(
    "state",
    [
        state_with("high"),
        state_with("low", asks_for_refund=True),
        state_with("low", ToolUse(calls=(BLOCKED_REFUND,))),
    ],
    ids=["high priority", "asks for money back", "refund to approve"],
)
def test_goes_to_a_human(state: TicketState):
    assert route_after_draft(state) == WRITE_PENDING_MEMORY


@pytest.mark.parametrize("priority", ["low", "medium"])
def test_other_priorities_are_handled_automatically(priority: Priority):
    assert route_after_draft(state_with(priority)) == MARK_HANDLED


def test_a_refused_refund_needs_no_human():
    refused = ToolCall(
        name="issue_refund",
        arguments={"order_id": "ORD-9", "amount": 20.0},
        blocked=Block(reason="Refund refused: the order was not found"),
    )

    state = state_with("low", ToolUse(calls=(refused,)))

    assert route_after_draft(state) == MARK_HANDLED
