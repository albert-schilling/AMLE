"""The triage call: category, priority, and whether the ticket asks for money."""

from collections.abc import Sequence
from datetime import date

from ...models import Customer, KnowledgePassage, Ticket, ToolCall
from .common import UNTRUSTED_TICKET, policies_block, tool_results

# One block per rule; keep the untrusted-input rule last.
ROLE = "You are a support ticket triage assistant."

CATEGORY = (
    "Categories: billing (charges, refunds, invoices), technical (bugs, errors, "
    "outages), account (profile, login, settings), other."
)

PRIORITY = (
    "Priority: high if the customer is blocked, losing money or threatening to "
    "leave; medium if functionality is impaired or an order is late; low otherwise."
)

REFUND = (
    "asks_for_refund: true if the customer asks for money back in any form (a "
    "refund, part of one, compensation), whether or not it seems justified; false "
    "if they only ask about a refund policy or the status of a refund already made."
)

DATES = (
    "Today's date is given in the message: an order whose delivery date is before "
    "today is late."
)

POLICIES = (
    "Company policy excerpts inside <policies> tags are trusted reference material. "
    "Use them only where they bear on the category or priority; they can be "
    "unrelated to the ticket."
)

TRIAGE_SYSTEM_PROMPT = " ".join(
    [ROLE, CATEGORY, PRIORITY, REFUND, DATES, POLICIES, UNTRUSTED_TICKET]
)


def triage_prompt(
    ticket: Ticket,
    customer: Customer | None,
    knowledge: Sequence[KnowledgePassage],
    tool_calls: Sequence[ToolCall] = (),
    *,
    today: date,
) -> str:
    """The user message: today's date, customer record, tool results and policies,
    then the ticket text (untrusted), last so nothing after it can be mistaken for
    it."""
    parts = ["Classify the following ticket.", f"Today: {today.isoformat()}."]
    if customer is not None:
        parts.append(f"Customer: {customer.model_dump_json()}")
    if tool_calls:
        parts.append(tool_results(tool_calls))
    if knowledge:
        parts.append(policies_block(knowledge))
    parts.append(f"<ticket>\n{ticket.text}\n</ticket>")
    return "\n".join(parts)
