from collections import Counter

from langgraph.runtime import Runtime

from ..models import TicketState, TicketUpdate, ToolCall
from ..observability import get_loggers
from ..tools import REFUND_TOOL, guarded_tools
from .context import WorkflowContext, require_context
from .names import ISSUE_REFUNDS

logger, safe_log = get_loggers(__name__)


def node_issue_refunds(
    state: TicketState, runtime: Runtime[WorkflowContext]
) -> TicketUpdate:
    """Issue the refunds a person approved, through the same guard, now with the
    approval. No model call. Safe to run again: the order server pays each request
    id (ticket, order, amount) at most once, a repeat comes back as skipped."""

    context = require_context(runtime, ISSUE_REFUNDS)
    ticket = state["ticket"]

    # The same guard as in use_tools, now told which refunds a person approved.
    approved = state["tool_use"].refund_requests
    tools = guarded_tools(
        context.tools, state["customer"], runtime.stream_writer, approved
    )

    refunds = tuple(
        tools.call(
            REFUND_TOOL,
            {
                "order_id": refund.order_id,
                "amount": refund.amount,
                "request_id": refund.request_id(ticket.id),
            },
        )
        for refund in approved
    )

    outcomes = Counter(refund_outcome(call) for call in refunds)
    safe_log.info(
        "Ticket %s refunds: %d paid, %d already paid before, %d not paid",
        ticket.id,
        outcomes["refunded"],
        outcomes["skipped"],
        outcomes["not paid"],
    )
    return {"refunds": refunds}


def refund_outcome(call: ToolCall) -> str:
    """refunded, skipped (this ticket's refund was paid before), or not paid
    (blocked, failed, or the order not found)."""
    status = call.result.get("status") if call.result else None
    if status in ("refunded", "skipped"):
        return str(status)
    return "not paid"
