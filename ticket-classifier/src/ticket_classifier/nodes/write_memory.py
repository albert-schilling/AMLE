from langgraph.runtime import Runtime

from ..models import Outcome, TriageState, TriageUpdate, memory_text
from ..observability import get_loggers
from ..workflow.context import WorkflowContext, require_context
from .names import WRITE_MEMORY

logger, safe_log = get_loggers(__name__)


def node_write_memory(
    state: TriageState, runtime: Runtime[WorkflowContext]
) -> TriageUpdate:
    """Remember the finished ticket for its customer: once, however often it runs."""
    context = require_context(runtime, WRITE_MEMORY)
    ticket = state["ticket"]

    if not ticket.customer_id:
        safe_log.info("Ticket %s has no customer id: no memory written", ticket.id)
        return {"memory_written": False}

    outcome: Outcome = "escalated" if state["escalation"].escalated else "handled"
    text = memory_text(
        ticket.id, state["classification"].category, outcome, ticket.text
    )
    written = context.memory.write(ticket.customer_id, ticket.id, text)

    safe_log.info(
        "Ticket %s memory %s", ticket.id, "written" if written else "already there"
    )
    return {"memory_written": written}
