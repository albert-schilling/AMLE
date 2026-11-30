from langgraph.types import StreamWriter

from ..config import get_settings
from ..llm import draft_reply
from ..models import TriageState, TriageUpdate
from ..observability import get_loggers
from .triage import ignore_event

logger, safe_log = get_loggers(__name__)


def node_draft_reply(
    state: TriageState, writer: StreamWriter = ignore_event
) -> TriageUpdate:
    """Draft a reply from the policy passages, with citations. Raises ``ReplyError``."""
    settings = get_settings()
    ticket = state["ticket"]
    passages = state["retrieval"].passages
    model = settings.reply_model or settings.model

    writer({"event": "drafting reply", "ticket_id": ticket.id, "model": model})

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
