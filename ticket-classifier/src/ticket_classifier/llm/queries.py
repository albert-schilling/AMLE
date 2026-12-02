"""The search query for a ticket, written by the model."""

from pydantic_ai import Agent, NativeOutput
from pydantic_ai.exceptions import UnexpectedModelBehavior

from ..config import get_settings
from ..models import Retrieval, SearchQuery, Ticket
from ..observability import get_loggers
from .client import anthropic_model
from .prompts import QUERY_SYSTEM_PROMPT, REWORD_SYSTEM_PROMPT, query_prompt

logger, safe_log = get_loggers(__name__)

# The instructions differ per call: a first query or a reworded one.
query_agent = Agent(
    output_type=NativeOutput(SearchQuery),
    retries=0,  # no second call: the fallback is safe
)


def write_query(ticket: Ticket, retrieval: Retrieval) -> str:
    """The next search query for the ticket; after a failed search, a reworded one.

    Falls back to the ticket text if the model gives no usable query. An API error
    is raised: the ticket fails like a triage failure.
    """

    settings = get_settings()
    instructions = REWORD_SYSTEM_PROMPT if retrieval.attempts else QUERY_SYSTEM_PROMPT

    try:
        result = query_agent.run_sync(
            query_prompt(ticket, retrieval),
            instructions=instructions,
            model=anthropic_model(settings.query_model_name),
            model_settings={"max_tokens": settings.query_max_tokens},
        )
    except UnexpectedModelBehavior:
        return ticket_text_instead(ticket, "no valid output")

    query = result.output.query.strip()
    if not query:
        return ticket_text_instead(ticket, "empty query")

    return query


def ticket_text_instead(ticket: Ticket, reason: str) -> str:
    safe_log.warning(
        "Ticket %s: no usable search query (%s), searching the ticket text",
        ticket.id,
        reason,
    )

    return ticket.text
