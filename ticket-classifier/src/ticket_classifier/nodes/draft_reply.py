from langgraph.runtime import Runtime

from ..config import get_settings
from ..llm import draft_reply
from ..models import TicketState, TicketUpdate
from ..observability import get_loggers
from .context import WorkflowContext

logger, safe_log = get_loggers(__name__)


def node_draft_reply(
    state: TicketState, runtime: Runtime[WorkflowContext]
) -> TicketUpdate:
    """Draft a reply from the policy passages, with citations. Raises ``ReplyError``."""
    ticket = state["ticket"]
    passages = state["retrieval"].passages

    runtime.stream_writer(
        {
            "event": "drafting reply",
            "ticket_id": ticket.id,
            "model": get_settings().reply_model_name,
        }
    )

    reply = draft_reply(
        ticket,
        state["customer"],
        state["classification"],
        passages,
        state["recalled"].memories,
        state["tool_use"].calls,
    )

    safe_log.info(
        "Ticket %s reply drafted, citations=%d sources=%s",
        ticket.id,
        len(reply.citations),
        ", ".join(c.citation for c in reply.citations) or "none",
    )
    return {"reply": reply}
