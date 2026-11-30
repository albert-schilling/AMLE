from typing import Any

from langgraph.types import StreamWriter

from ..config import get_settings
from ..llm import classify_ticket
from ..models import TriageState, TriageUpdate


def ignore_event(event: Any) -> None:
    """Default stream writer: drop the event when the node runs outside a graph."""


def node_triage(
    state: TriageState, writer: StreamWriter = ignore_event
) -> TriageUpdate:
    """Classify the ticket: category and priority. Raises ``TriageError``."""
    ticket = state["ticket"]
    writer(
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
