"""How hard to search the knowledge base for a ticket, chosen by the model."""

from pydantic_ai import Agent, NativeOutput
from pydantic_ai.exceptions import UnexpectedModelBehavior

from ..config import get_settings
from ..models import RetrievalStrategy, StrategyChoice, Ticket
from ..observability import get_loggers
from .client import anthropic_model
from .prompts import STRATEGY_SYSTEM_PROMPT, strategy_prompt

logger, safe_log = get_loggers(__name__)

strategy_agent = Agent(
    output_type=NativeOutput(StrategyChoice),
    instructions=STRATEGY_SYSTEM_PROMPT,
    retries=0,  # no second call: the fallback is safe
)


def choose_strategy(ticket: Ticket) -> RetrievalStrategy:
    """``direct``, ``retrieve`` or ``iterative`` for the ticket.

    Falls back to ``iterative`` if the model gives no usable answer: a wrong choice
    should search more, never skip a real question. An API error is raised: the
    ticket fails like a triage failure.
    """

    settings = get_settings()

    try:
        result = strategy_agent.run_sync(
            strategy_prompt(ticket),
            model=anthropic_model(settings.strategy_model_name),
            model_settings={"max_tokens": settings.strategy_max_tokens},
        )
    except UnexpectedModelBehavior:
        return iterative_instead(ticket, "no valid output")

    return result.output.strategy


def iterative_instead(ticket: Ticket, reason: str) -> RetrievalStrategy:
    safe_log.warning(
        "Ticket %s: no usable strategy (%s), searching iteratively", ticket.id, reason
    )

    return "iterative"
