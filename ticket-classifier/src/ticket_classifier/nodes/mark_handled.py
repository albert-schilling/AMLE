from ..models import NotEscalated, TicketState, TicketUpdate


def node_mark_handled(state: TicketState) -> TicketUpdate:
    """Record that the ticket was handled automatically, with no human."""
    return {"escalation": NotEscalated()}
