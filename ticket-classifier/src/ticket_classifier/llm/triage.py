"""The triage call: category, priority and whether the ticket asks for money back.

A Pydantic AI agent holds the contract (``TicketClassification``), retries invalid
output once, and fixes the rules in ``policy/triage.py`` in code.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from pydantic_ai import Agent, NativeOutput, RunContext
from pydantic_ai.exceptions import UnexpectedModelBehavior

from ..config import get_settings
from ..models import (
    Customer,
    KnowledgePassage,
    Ticket,
    TicketClassification,
    ToolCall,
)
from ..observability import get_loggers
from ..policy import apply_triage_rules
from .client import anthropic_model
from .prompts import TRIAGE_SYSTEM_PROMPT, triage_prompt

logger, safe_log = get_loggers(__name__)


class TriageError(RuntimeError):
    """No valid classification: a refusal, ``max_tokens``, or invalid output after
    the retry."""


@dataclass(frozen=True)
class TriageDeps:
    """What the output validator needs besides the answer."""

    ticket_id: str
    tool_calls: tuple[ToolCall, ...]
    today: date


triage_agent = Agent(
    output_type=NativeOutput(TicketClassification),
    deps_type=TriageDeps,
    instructions=TRIAGE_SYSTEM_PROMPT,
    retries=1,  # one more try after invalid output, then TriageError
)


@triage_agent.output_validator
def fix_by_rules(
    context: RunContext[TriageDeps], output: TicketClassification
) -> TicketClassification:
    """Rules the type cannot express, fixed in code: no second model call."""

    fixed = apply_triage_rules(output, context.deps.tool_calls, context.deps.today)
    if fixed.rules_applied:
        safe_log.info(
            "Ticket %s triage fixed: %s",
            context.deps.ticket_id,
            "; ".join(fixed.rules_applied),
        )

    return fixed.classification


def classify_ticket(
    ticket: Ticket,
    customer: Customer | None,
    passages: Sequence[KnowledgePassage],
    tool_calls: Sequence[ToolCall] = (),
) -> TicketClassification:
    """Classify the ticket with one call, two after invalid output.

    Raises ``TriageError`` if the model gives no valid classification. An API error
    is raised as it is: the ticket fails either way.
    """

    settings = get_settings()
    today = date.today()
    prompt = triage_prompt(ticket, customer, passages, tool_calls, today=today)

    try:
        result = triage_agent.run_sync(
            prompt,
            deps=TriageDeps(ticket.id, tuple(tool_calls), today),
            model=anthropic_model(settings.model),
            model_settings={"max_tokens": settings.max_tokens},
        )
    except UnexpectedModelBehavior:
        # "from None": the error can quote the model's text.
        raise TriageError(f"No valid classification for ticket {ticket.id}") from None

    return result.output
