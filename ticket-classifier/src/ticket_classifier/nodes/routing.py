from typing import Literal

from ..config import get_settings
from ..models import RetrievalStrategy, TicketState
from .names import MARK_HANDLED, REFORMULATE, RETRIEVAL_DONE, WRITE_PENDING_MEMORY


def route_by_priority(
    state: TicketState,
) -> Literal["write_pending_memory", "mark_handled"]:
    """High priority goes to a human (remembered first), everything else is handled
    automatically.

    Returns node names: LangGraph reads the possible targets from the ``Literal``
    return type, so no path map is needed.
    """
    if state["classification"].priority == "high":
        return WRITE_PENDING_MEMORY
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
