"""What our MCP server hands out: the public contract with other teams' agents.

Separate from the models the workflow uses, so those can change without changing
what clients see. The docstrings become the tools' output schemas.
"""

from typing import Self

from pydantic import BaseModel, ConfigDict

from .domain import Customer
from .knowledge import KnowledgePassage


class PolicyPassage(BaseModel):
    """One passage of a support policy."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    source: str
    """Policy document, e.g. ``refunds.md``."""

    ordinal: int
    """Position of the passage in its document, from 0. Cite it as source#ordinal,
    e.g. ``refunds.md#1``."""

    text: str

    score: float
    """Cosine similarity to the query: 1 same meaning, around 0.5 unrelated."""

    @classmethod
    def from_passage(cls, passage: KnowledgePassage) -> Self:
        return cls(
            source=passage.source,
            ordinal=passage.ordinal,
            text=passage.text,
            score=passage.score,
        )


class PolicySearchResult(BaseModel):
    """The passages closest in meaning to the query."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    passages: list[PolicyPassage]
    """Best first. No minimum score is applied: judge the scores yourself."""


class CustomerLookup(BaseModel):
    """The result of looking up one customer."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    found: bool
    """False: no customer has this id."""

    customer_id: str
    """The id that was looked up."""

    customer: Customer | None = None
    """The customer's record; None when not found."""
