"""Customer memory: one short line per ticket, recalled on the next ones."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from .domain import Category

Outcome = Literal["handled", "escalated", "in review"]
"""``in review``: the ticket waits for a human; the answer replaces it."""


class Memory(BaseModel):
    """A recalled line about one of the customer's earlier tickets."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    ticket_id: str
    """The earlier ticket this line is about."""

    text: str
    """``(ticket T-1, billing, handled) <ticket text>``: customer text, so untrusted
    and never exported."""

    score: float
    """Cosine similarity to the current ticket."""


class Recall(BaseModel):
    """What ``recall_memory`` found for the ticket; empty before it ran."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    memories: tuple[Memory, ...] = ()
    """Best first, all at or above ``MEMORY_MIN_SCORE``."""


def memory_text(
    ticket_id: str,
    category: Category,
    outcome: Outcome,
    ticket_text: str,
    max_chars: int,
) -> str:
    """The line ``write_memory`` stores: ticket, category, outcome, then the text,
    cut to ``max_chars`` with "..." at the end."""
    if len(ticket_text) > max_chars:
        ticket_text = ticket_text[:max_chars].rstrip() + "..."
    return f"(ticket {ticket_id}, {category}, {outcome}) {ticket_text}"
