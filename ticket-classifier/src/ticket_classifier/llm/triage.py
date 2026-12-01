"""The triage call: category and priority for a ticket, as structured output."""

from collections.abc import Sequence
from datetime import date

from pydantic import ValidationError

from ..config import get_settings
from ..models import (
    Customer,
    KnowledgePassage,
    Ticket,
    TicketClassification,
    ToolCall,
)
from .client import get_client
from .prompts import SYSTEM_PROMPT, create_prompt


class TriageError(RuntimeError):
    """The model gave no valid classification, e.g. a refusal or hitting max_tokens."""


def classify_ticket(
    ticket: Ticket,
    customer: Customer | None,
    passages: Sequence[KnowledgePassage],
    tool_calls: Sequence[ToolCall] = (),
) -> TicketClassification:
    """Classify the ticket with one structured-output call.

    Raises ``TriageError`` if the model gives no valid classification.
    """
    settings = get_settings()
    try:
        output = get_client().messages.parse(
            model=settings.model,
            max_tokens=settings.max_tokens,
            system=SYSTEM_PROMPT,
            messages=[
                {
                    "role": "user",
                    "content": create_prompt(
                        ticket, customer, passages, tool_calls, today=date.today()
                    ),
                }
            ],
            output_format=TicketClassification,
        )
    except ValidationError:
        # "from None": the validation error quotes the model's text.
        raise TriageError(f"Invalid model output for ticket {ticket.id}") from None

    if output.parsed_output is None:
        raise TriageError(
            f"No classification for ticket {ticket.id} "
            f"(stop_reason={output.stop_reason})"
        )
    return output.parsed_output
