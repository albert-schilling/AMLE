from langgraph.runtime import Runtime

from ..config import get_settings
from ..models import TicketState, TicketUpdate
from ..observability import get_loggers
from .context import WorkflowContext, require_context
from .names import CHOOSE_STRATEGY

logger, safe_log = get_loggers(__name__)


def node_choose_strategy(
    state: TicketState, runtime: Runtime[WorkflowContext]
) -> TicketUpdate:
    """Decide how hard to search: not at all, once, or with rewords."""
    context = require_context(runtime, CHOOSE_STRATEGY)
    ticket = state["ticket"]
    settings = get_settings()

    runtime.stream_writer(
        {
            "event": "choosing retrieval strategy",
            "ticket_id": ticket.id,
            "model": settings.strategy_model_name,
        }
    )
    strategy = context.choose_strategy(ticket)

    safe_log.info("Ticket %s retrieval strategy: %s", ticket.id, strategy)
    return {"retrieval": state["retrieval"].with_strategy(strategy)}
