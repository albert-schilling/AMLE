from typing import Literal

from ..config import get_settings
from ..models import RetrievalStrategy, TicketState
from .names import (
    ISSUE_REFUNDS,
    MARK_HANDLED,
    REFORMULATE,
    RETRIEVAL_DONE,
    WRITE_MEMORY,
    WRITE_PENDING_MEMORY,
)


def route_after_draft(
    state: TicketState,
) -> Literal["write_pending_memory", "mark_handled"]:
    """High priority, a ticket asking for money back, or a refund to approve goes to
    a human (remembered first); everything else is handled automatically. A refund
    asked for in the ticket reaches a person even if no refund tool was called.

    Returns node names: LangGraph reads the possible targets from the ``Literal``
    return type, so no path map is needed.
    """
    classification = state["classification"]

    high_priority = classification.priority == "high"
    asks_for_money = classification.asks_for_refund
    refund_to_approve = bool(state["tool_use"].refund_requests)

    if high_priority or asks_for_money or refund_to_approve:
        return WRITE_PENDING_MEMORY
    return MARK_HANDLED


def route_after_review(
    state: TicketState,
) -> Literal["issue_refunds", "write_memory"]:
    """Approved refunds are issued; otherwise the ticket is done."""

    if state.get("refunds_approved") and state["tool_use"].refund_requests:
        return ISSUE_REFUNDS
    return WRITE_MEMORY


def route_by_strategy(state: TicketState) -> RetrievalStrategy:
    """``direct`` skips the search, ``retrieve`` and ``iterative`` start it.

    Returns the strategy as label: ``graph.py`` maps it to a node, and the diagram
    shows it on the edge. A run that has not chosen yet has the safe default,
    ``iterative``.
    """
    return state["retrieval"].strategy


def route_after_critique(
    state: TicketState,
) -> Literal["reformulate", "retrieval_done"]:
    """Search again with a new query while the result is weak and attempts are left.

    The only way back in the graph; ``KNOWLEDGE_MAX_ATTEMPTS`` bounds it. Returns
    labels, not node names: ``graph.py`` maps them, and the diagram shows them on
    the edges.
    """

    can_reword = state["retrieval"].can_reword(get_settings().knowledge_max_attempts)

    if can_reword:
        return REFORMULATE
    return RETRIEVAL_DONE
