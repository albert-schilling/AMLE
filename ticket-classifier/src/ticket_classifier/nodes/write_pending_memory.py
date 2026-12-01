from langgraph.runtime import Runtime

from ..models import TicketState, TicketUpdate
from .context import WorkflowContext, require_context
from .names import WRITE_PENDING_MEMORY
from .write_memory import remember


def node_write_pending_memory(
    state: TicketState, runtime: Runtime[WorkflowContext]
) -> TicketUpdate:
    """Remember the ticket before it pauses, so a follow-up sent during the review
    sees it. ``write_memory`` replaces the line once a human answered."""
    context = require_context(runtime, WRITE_PENDING_MEMORY)
    return remember(context, state, "in review")
