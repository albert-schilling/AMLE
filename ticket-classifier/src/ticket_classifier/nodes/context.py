"""What every workflow run gets besides its state: LangGraph's runtime context.

Not saved in checkpoints, so it can hold a database connection.
"""

from dataclasses import dataclass
from typing import Protocol

from langgraph.runtime import Runtime

from ..llm import ToolProvider
from ..models import KnowledgePassage, Memory, Retrieval, RetrievalStrategy, Ticket


class KnowledgeSearch(Protocol):
    """What the workflow needs from the knowledge base; tests use a fake."""

    def require_index(self) -> int: ...

    def search(self, query: str, k: int) -> list[KnowledgePassage]: ...


class CustomerMemory(Protocol):
    """What the workflow needs from the memory store; tests use a fake.

    ``memory.MemoryStore`` keeps it in PostgreSQL.
    """

    def write(self, customer_id: str, ticket_id: str, text: str) -> bool: ...

    def recall(
        self,
        customer_id: str,
        query: str,
        *,
        exclude_ticket_id: str,
        k: int,
        min_score: float,
    ) -> tuple[Memory, ...]: ...


class QueryWriter(Protocol):
    """Writes the next search query for a ticket; after failed searches, a new one.

    ``llm.write_query`` asks the model; tests use a fake.
    """

    def __call__(self, ticket: Ticket, retrieval: Retrieval) -> str: ...


class StrategyChooser(Protocol):
    """Decides how hard to search for a ticket.

    ``llm.choose_strategy`` asks the model; tests use a fake.
    """

    def __call__(self, ticket: Ticket) -> RetrievalStrategy: ...


@dataclass(frozen=True)
class WorkflowContext:
    knowledge: KnowledgeSearch
    memory: CustomerMemory
    tools: ToolProvider
    write_query: QueryWriter
    choose_strategy: StrategyChooser


class MissingContextError(RuntimeError):
    """The run was started without a ``WorkflowContext``."""


def require_context(runtime: Runtime[WorkflowContext], node: str) -> WorkflowContext:
    """The run's context; raises ``MissingContextError`` if it was started without."""
    if runtime.context is None:
        raise MissingContextError(f"{node} needs a WorkflowContext")
    return runtime.context
