"""Our own capabilities as an MCP server: policy search and customer lookup.

Another team's agent can call them over the Model Context Protocol. The tools only
call the functions the workflow uses; nothing is written twice. The type hints are
the schema; the return types, public models in ``models/published.py``, are the
output schema. Started by ``ticket-classifier mcp-serve`` over stdio.
"""

from collections.abc import Callable
from typing import Annotated, Protocol

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from ..models import (
    Customer,
    CustomerLookup,
    KnowledgePassage,
    PolicyPassage,
    PolicySearchResult,
)
from ..storage import get_customer

MAX_PASSAGES = 10
"""The most passages one search returns, so a client cannot pull the whole index."""


class PolicySearch(Protocol):
    """What the server needs from the knowledge base; tests use a stub."""

    def search(self, query: str, k: int) -> list[KnowledgePassage]: ...


def build_server(
    knowledge: PolicySearch,
    customers: Callable[[str], Customer | None] = get_customer,
) -> FastMCP:
    """A server with two tools, on the knowledge base and customer lookup given."""

    server = FastMCP("ticket-classifier")

    @server.tool()
    def search_policy(
        query: str, k: Annotated[int, Field(ge=1, le=MAX_PASSAGES)] = 3
    ) -> PolicySearchResult:
        """Support policy passages closest in meaning to the query, best first,
        with a score to judge them by."""

        passages = knowledge.search(query, k)
        return PolicySearchResult(
            passages=[PolicyPassage.from_passage(passage) for passage in passages]
        )

    @server.tool()
    def look_up_customer(customer_id: str) -> CustomerLookup:
        """A customer's record by id, e.g. "1001": name, email, plan, products,
        account age and refunds in the last 90 days. An unknown id is not an
        error: found is false."""

        customer = customers(customer_id)

        return CustomerLookup(
            found=customer is not None, customer_id=customer_id, customer=customer
        )

    return server
