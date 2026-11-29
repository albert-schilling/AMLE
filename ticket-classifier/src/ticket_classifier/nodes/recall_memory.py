from langgraph.runtime import Runtime

from ..config import get_settings
from ..models import Recall, TriageState, TriageUpdate
from ..observability import get_loggers
from ..workflow.context import WorkflowContext, require_context
from .names import RECALL_MEMORY

logger, safe_log = get_loggers(__name__)


def node_recall_memory(
    state: TriageState, runtime: Runtime[WorkflowContext]
) -> TriageUpdate:
    """Recall the customer's earlier tickets that fit this one, as background for
    the reply. Nothing without a customer id: there is no one to scope by."""
    context = require_context(runtime, RECALL_MEMORY)
    ticket = state["ticket"]

    if not ticket.customer_id:
        safe_log.info("Ticket %s has no customer id: no memory recalled", ticket.id)
        return {"recalled": Recall()}

    settings = get_settings()
    memories = context.memory.recall(
        ticket.customer_id,
        ticket.text,
        exclude_ticket_id=ticket.id,
        k=settings.memory_top_k,
        min_score=settings.memory_min_score,
    )
    safe_log.info(
        "Ticket %s recalled %d memories: %s",
        ticket.id,
        len(memories),
        ", ".join(f"{m.ticket_id} ({m.score:.2f})" for m in memories) or "none",
    )

    return {"recalled": Recall(memories=memories)}
