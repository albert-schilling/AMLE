from langgraph.runtime import Runtime

from ..config import get_settings
from ..llm import classify_ticket
from ..models import TicketState, TicketUpdate
from .context import WorkflowContext


def node_triage(state: TicketState, runtime: Runtime[WorkflowContext]) -> TicketUpdate:
    """Classify the ticket: category and priority. Raises ``TriageError``."""
    ticket = state["ticket"]
    runtime.stream_writer(
        {
            "event": "calling model",
            "ticket_id": ticket.id,
            "model": get_settings().model,
        }
    )
    classification = classify_ticket(
        ticket,
        state["customer"],
        state["retrieval"].passages,
        state["tool_use"].calls,
    )
    return {"classification": classification}
