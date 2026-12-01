"""The search query for the knowledge base, and its rewording after a weak
search."""

from ...models import Retrieval, Ticket
from .common import UNTRUSTED_TICKET, policies_block

QUERY_ROLE = (
    "You write search queries for a knowledge base of company support policies."
)

QUERY_FORMAT = (
    "Answer with a few keywords that name the policy topic of the ticket, e.g. "
    "'refund double charge'. No punctuation, and no names, order numbers or other "
    "personal data."
)

REWORD = (
    "The queries inside <tried_queries> tags found no passage close enough. Write a "
    "different query: try a synonym, a broader term or the policy area. The "
    "passages the last query found are inside <policies> tags, to show what to move "
    "away from."
)

QUERY_SYSTEM_PROMPT = " ".join([QUERY_ROLE, QUERY_FORMAT, UNTRUSTED_TICKET])
REWORD_SYSTEM_PROMPT = " ".join([QUERY_ROLE, QUERY_FORMAT, REWORD, UNTRUSTED_TICKET])


def query_prompt(ticket: Ticket, retrieval: Retrieval) -> str:
    """The user message that asks the model for a search query.

    On the first search it holds only the ticket. When rewording, it also lists the
    queries that failed and the weak passages the last one found. The ticket comes
    last, so nothing after it can be mistaken for ticket text.
    """
    parts = ["Write a search query for the following ticket."]
    if retrieval.queries:
        tried = "\n".join(f"- {query}" for query in retrieval.queries)
        parts.append(f"<tried_queries>\n{tried}\n</tried_queries>")
    if retrieval.weak_passages:
        parts.append(policies_block(retrieval.weak_passages))
    parts.append(f"<ticket>\n{ticket.text}\n</ticket>")
    return "\n".join(parts)
