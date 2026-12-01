from langgraph.types import interrupt

from ..models import (
    Escalated,
    Escalation,
    EscalationRequest,
    HumanAnswer,
    NotEscalated,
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
    if refunds:
        question += " Should the refunds be issued?"
        answer_format["refund_approved"] = "bool"
    elif state["classification"].asks_for_refund:
        question += " The customer asks for money back; no refund was requested."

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
    refunds_approved = answer.get("refund_approved", False)
    safe_log.info(
        "Ticket %s human answer: approved=%s, refunds approved=%s",
        ticket_id,
        answer["approved"],
        refunds_approved,
    )
    logger.info("Ticket %s human note: %r", ticket_id, answer["note"])

    escalation: Escalation = NotEscalated()
    if answer["approved"]:
        reason = answer["note"] or "A reviewer took over"
        escalation = Escalated(escalation_reason=reason)

    return {"escalation": escalation, "refunds_approved": refunds_approved}
