from langgraph.types import interrupt

from ..models import (
    Escalated,
    Escalation,
    EscalationRequest,
    HumanAnswer,
    NotEscalated,
    RefundOrder,
    TicketState,
    TicketUpdate,
)
from ..observability import get_loggers

logger, safe_log = get_loggers(__name__)


def escalation_request(state: TicketState) -> EscalationRequest:
    """What a person needs to decide whether to take over the ticket, and whether
    to issue the refunds it asks for."""

    refunds = list(state["tool_use"].refund_requests)

    question = "Should a human take over this ticket?"
    answer_format = {"approved": "bool", "note": "str"}
    asks_for_refund = state["classification"].asks_for_refund
    if refunds:
        question += " Should the refunds be issued?"
        answer_format["refund_approved"] = "bool"
    elif asks_for_refund:
        question += (
            " The customer asks for money back; no refund was requested. Enter one"
            " to issue it."
        )
    if refunds or asks_for_refund:
        answer_format["refund"] = "{order_id: str, amount: float}, optional"

    return {
        "question": question,
        "answer_format": answer_format,
        "ticket": state["ticket"],
        "customer": state["customer"],
        "classification": state["classification"],
        "policies": list(state["retrieval"].passages),
        "reply": state["reply"],
        "refunds": refunds,
    }


def node_human_review(state: TicketState) -> TicketUpdate:
    """Pause the run until a person answers with a ``HumanAnswer``."""

    # Runs again on resume: everything above interrupt() must be safe to repeat.
    answer: HumanAnswer = interrupt(escalation_request(state))

    ticket_id = state["ticket"].id
    to_issue = refunds_to_issue(state, answer)
    safe_log.info(
        "Ticket %s human answer: approved=%s, refunds to issue=%d",
        ticket_id,
        answer["approved"],
        len(to_issue),
    )
    logger.info("Ticket %s human note: %r", ticket_id, answer["note"])

    escalation: Escalation = NotEscalated()
    if answer["approved"]:
        reason = answer["note"] or "A reviewer took over"
        escalation = Escalated(escalation_reason=reason)

    return {"escalation": escalation, "refunds_to_issue": to_issue}


def refunds_to_issue(
    state: TicketState, answer: HumanAnswer
) -> tuple[RefundOrder, ...]:
    """The requested refunds if approved, plus the one the reviewer entered; each
    refund once. The guard checks them all again before anything is paid."""

    orders: list[RefundOrder] = []
    if answer.get("refund_approved", False):
        orders += [request.order() for request in state["tool_use"].refund_requests]

    entered = answer.get("refund")
    if entered is not None:
        orders.append(
            RefundOrder(order_id=entered["order_id"], amount=entered["amount"])
        )

    unique: list[RefundOrder] = []
    for order in orders:
        if not any(known.matches(order.order_id, order.amount) for known in unique):
            unique.append(order)

    return tuple(unique)
