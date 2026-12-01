from langgraph.runtime import Runtime

from ..config import get_settings
from ..models import Outcome, TicketState, TicketUpdate, memory_text
from ..observability import get_loggers
from .context import WorkflowContext, require_context
from .names import WRITE_MEMORY

logger, safe_log = get_loggers(__name__)


def node_write_memory(
    state: TicketState, runtime: Runtime[WorkflowContext]
) -> TicketUpdate:
    """Remember the finished ticket with its outcome. Replaces the ``in review`` line
    of a paused ticket."""
    context = require_context(runtime, WRITE_MEMORY)
    outcome: Outcome = "escalated" if state["escalation"].escalated else "handled"
    return remember(context, state, outcome)


def remember(
    context: WorkflowContext, state: TicketState, outcome: Outcome
) -> TicketUpdate:
    """Write the ticket's memory line for its customer. Safe to repeat: the same line
    is not written twice."""
    ticket = state["ticket"]

    if not ticket.customer_id:
        safe_log.info("Ticket %s has no customer id: no memory written", ticket.id)
        return {"memory_written": False}

    text = memory_text(
        ticket.id,
        state["classification"].category,
        outcome,
        ticket.text,
        get_settings().memory_text_max_chars,
    )
    written = context.memory.write(ticket.customer_id, ticket.id, text)

    safe_log.info(
        "Ticket %s memory %s (%s)",
        ticket.id,
        "written" if written else "already there",
        outcome,
    )
    return {"memory_written": written}
