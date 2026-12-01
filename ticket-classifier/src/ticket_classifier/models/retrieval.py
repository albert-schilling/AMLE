"""One ticket's knowledge retrieval: how hard to search, the queries, the results,
and the model's answers that steer it."""

from collections.abc import Sequence
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator

from .knowledge import KnowledgePassage


class RetrievalResult(BaseModel):
    """One search's policy passages, split at the confidence threshold."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    passages: tuple[KnowledgePassage, ...]
    """At or above ``min_score``, best first: what triage and the reply get."""

    weak: tuple[KnowledgePassage, ...]
    """Found, but below ``min_score``; shown to a reword so it can move away."""

    min_score: float
    """The threshold used: ``KNOWLEDGE_MIN_SCORE`` at search time."""

    @classmethod
    def split(
        cls, found: Sequence[KnowledgePassage], min_score: float
    ) -> RetrievalResult:
        """Split search hits at ``min_score``; the order of ``found`` is kept."""
        return cls(
            passages=tuple(p for p in found if p.score >= min_score),
            weak=tuple(p for p in found if p.score < min_score),
            min_score=min_score,
        )

    @property
    def has_sources(self) -> bool:
        """False: nothing passed the threshold, so the reply cites no policy."""
        return bool(self.passages)

    @property
    def dropped(self) -> int:
        """How many hits were below the threshold."""
        return len(self.weak)

    @property
    def top_score(self) -> float | None:
        """The score of the best passage that passed the threshold; None if none
        passed. On the span as ``knowledge.top_score``."""
        return self.passages[0].score if self.passages else None

    @property
    def best_found_score(self) -> float | None:
        """The highest score found, passed or not; None if the search found nothing.
        Unlike ``top_score`` it shows how close a weak search came."""
        return max((p.score for p in self.passages + self.weak), default=None)


RetrievalStrategy = Literal["direct", "retrieve", "iterative"]
"""How hard to search: ``direct`` not at all (the ticket asks nothing a policy
answers), ``retrieve`` once, ``iterative`` with rewords up to
``KNOWLEDGE_MAX_ATTEMPTS``."""


class StrategyChoice(BaseModel):
    """The model's answer when asked how hard to search."""

    strategy: RetrievalStrategy


class RetrievalStepError(RuntimeError):
    """A retrieval node ran before the step it needs: the graph is wired wrong."""


class Retrieval(BaseModel):
    """The knowledge retrieval of one ticket: how hard to search, every query tried,
    the latest result and the critique's verdict on it. Immutable: each step returns
    a new object."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    strategy: RetrievalStrategy = "iterative"
    """How hard to search. ``iterative`` until ``choose_strategy`` decides: the safe
    default searches the most."""

    queries: tuple[str, ...] = ()
    """Every query so far, oldest first. Its length is the number of searches."""

    result: RetrievalResult | None = None
    """The result of the latest query; None until it has been searched."""

    ok: bool | None = None
    """The critique's verdict on ``result``; None until it has been judged."""

    @model_validator(mode="after")
    def steps_in_order(self) -> Self:
        """A result needs a query, a verdict needs a result; ``direct`` searches
        nothing."""
        if self.strategy == "direct" and self.queries:
            raise ValueError("a direct retrieval has no queries")
        if self.result is not None and not self.queries:
            raise ValueError("a search result needs a query")
        if self.ok is not None and self.result is None:
            raise ValueError("a verdict needs a search result")
        return self

    @property
    def query(self) -> str | None:
        """The latest query, the one ``result`` belongs to."""
        return self.queries[-1] if self.queries else None

    @property
    def attempts(self) -> int:
        """Searches so far; ``KNOWLEDGE_MAX_ATTEMPTS`` bounds it."""
        return len(self.queries)

    @property
    def passages(self) -> tuple[KnowledgePassage, ...]:
        """The latest result's passages above the threshold: what triage and the
        reply get. Empty before the first search."""
        return self.result.passages if self.result else ()

    @property
    def weak_passages(self) -> tuple[KnowledgePassage, ...]:
        """The latest result's passages below the threshold, for a reword prompt."""
        return self.result.weak if self.result else ()

    def attempt_limit(self, max_attempts: int) -> int:
        """Searches this strategy allows: one for ``retrieve``, else
        ``max_attempts`` (the ``KNOWLEDGE_MAX_ATTEMPTS`` setting)."""
        return 1 if self.strategy == "retrieve" else max_attempts

    def can_reword(self, max_attempts: int) -> bool:
        """Judged weak with attempts left: worth another query. The one place that
        decides between a reword and going on."""
        return self.ok is False and self.attempts < self.attempt_limit(max_attempts)

    def with_strategy(self, strategy: RetrievalStrategy) -> Retrieval:
        """Decide how hard to search, before the first query."""
        return Retrieval(strategy=strategy, queries=self.queries)

    def with_query(self, query: str) -> Retrieval:
        """Start the next attempt. Result and verdict belonged to the previous query,
        so they are cleared."""
        return Retrieval(strategy=self.strategy, queries=(*self.queries, query))

    def with_result(self, result: RetrievalResult) -> Retrieval:
        """The latest query's result, not judged yet."""
        return Retrieval(strategy=self.strategy, queries=self.queries, result=result)

    def judged(self, ok: bool) -> Retrieval:
        """The critique's verdict on the latest result."""
        return Retrieval(
            strategy=self.strategy, queries=self.queries, result=self.result, ok=ok
        )


class SearchQuery(BaseModel):
    """The model's answer when asked for a search query."""

    query: str
    """A few keywords naming the policy topic."""
