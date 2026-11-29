"""How hard to search the knowledge base for a ticket, chosen by the model."""

from pydantic import ValidationError

from ..config import get_settings
from ..models import RetrievalStrategy, StrategyChoice, Ticket
from ..observability import get_loggers
from .client import get_client
from .prompts import STRATEGY_SYSTEM_PROMPT, strategy_prompt

logger, safe_log = get_loggers(__name__)


def choose_strategy(ticket: Ticket) -> RetrievalStrategy:
    """``direct``, ``retrieve`` or ``iterative`` for the ticket.

    Falls back to ``iterative`` if the model gives no usable answer: a wrong choice
    should search more, never skip a real question. An ``APIError`` is raised: the
    ticket fails like a triage failure.
    """
    settings = get_settings()
    try:
        output = get_client().messages.parse(
            model=settings.strategy_model or settings.model,
            max_tokens=settings.strategy_max_tokens,
            system=STRATEGY_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": strategy_prompt(ticket)}],
            output_format=StrategyChoice,
        )
    except ValidationError:
        return iterative_instead(ticket, "invalid output")

    if output.parsed_output is None:
        return iterative_instead(ticket, f"stop_reason={output.stop_reason}")
    return output.parsed_output.strategy


def iterative_instead(ticket: Ticket, reason: str) -> RetrievalStrategy:
    safe_log.warning(
        "Ticket %s: no usable strategy (%s), searching iteratively", ticket.id, reason
    )
    return "iterative"
