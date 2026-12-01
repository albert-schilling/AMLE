from typing import Literal

from ..config import get_settings
from ..models import RetrievalStrategy, TicketState
from .names import HUMAN_REVIEW, MARK_HANDLED, REFORMULATE, RETRIEVAL_DONE


def route_by_priority(state: TicketState) -> Literal["human_review", "mark_handled"]:
    """High priority goes to a human, everything else is handled automatically.

    Returns node names: LangGraph reads the possible targets from the ``Literal``
    return type, so no path map is needed.
    """
    if state["classification"].priority == "high":
        return HUMAN_REVIEW
    return MARK_HANDLED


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
