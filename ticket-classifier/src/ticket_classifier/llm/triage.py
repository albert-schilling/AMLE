"""The triage call: category, priority and whether the ticket asks for money back,
as structured output, held by a Pydantic AI agent.

The agent has no model at import: it needs no API key until it runs, and tests pass
a fake model. The real model is built per call from the settings, on our Anthropic
client with its telemetry settings. Pydantic AI's own spans stay off (its default):
they would carry the ticket text.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import pydantic_ai
from pydantic_ai import Agent, NativeOutput, RunContext
from pydantic_ai.exceptions import ModelAPIError, UnexpectedModelBehavior
from pydantic_ai.models import Model
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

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
from .client import new_async_client
from .prompts import SYSTEM_PROMPT, create_prompt

logger, safe_log = get_loggers(__name__)

# The CLI owns its console: no first-run banner from Pydantic AI.
pydantic_ai.BANNER_ENABLED = False


class TriageError(RuntimeError):
    """No valid classification: a refusal, ``max_tokens``, invalid output after the
    retry, or an API error."""


@dataclass(frozen=True)
class TriageDeps:
    """What the output validator needs besides the answer."""

    ticket_id: str
    tool_calls: tuple[ToolCall, ...]
    today: date


triage_agent = Agent(
    # Native structured output: the API guarantees the form, the SDK validates it.
    output_type=NativeOutput(TicketClassification),
    deps_type=TriageDeps,
    system_prompt=SYSTEM_PROMPT,
    # One more try after invalid output, then TriageError.
    retries=1,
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


def triage_model() -> Model:
    """The real model, from the settings. Built per call: reads the API key."""

    provider = AnthropicProvider(anthropic_client=new_async_client())
    return AnthropicModel(get_settings().model, provider=provider)


def classify_ticket(
    ticket: Ticket,
    customer: Customer | None,
    passages: Sequence[KnowledgePassage],
    tool_calls: Sequence[ToolCall] = (),
) -> TicketClassification:
    """Classify the ticket with one structured-output call, two after invalid
    output.

    Raises ``TriageError`` if the model gives no valid classification.
    """

    today = date.today()
    prompt = create_prompt(ticket, customer, passages, tool_calls, today=today)
    deps = TriageDeps(ticket.id, tuple(tool_calls), today)

    try:
        result = triage_agent.run_sync(
            prompt,
            deps=deps,
            model=triage_model(),
            model_settings={"max_tokens": get_settings().max_tokens},
        )
    except UnexpectedModelBehavior:
        # "from None": the error can quote the model's text.
        raise TriageError(f"No valid classification for ticket {ticket.id}") from None
    except ModelAPIError as error:
        raise TriageError(
            f"API error for ticket {ticket.id}: {type(error).__name__}"
        ) from error

    return result.output
