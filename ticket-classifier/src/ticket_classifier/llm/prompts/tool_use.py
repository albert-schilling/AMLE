"""The tool-use call: look up data from connected services before triage."""

from ...models import Ticket
from .common import UNTRUSTED_TICKET

TOOL_ROLE = (
    "You look up data for a customer support ticket before it is classified and "
    "answered. Only look things up; do not answer the ticket."
)

TOOL_RULES = (
    "Call a tool when the ticket needs data it provides, e.g. the status of an order "
    "the ticket names. Use only values written in the ticket or given as the "
    "customer id; never guess an argument. If no tool fits, call none. When you have "
    "what the ticket needs, reply with the single word: done."
)

TOOL_SYSTEM_PROMPT = " ".join([TOOL_ROLE, TOOL_RULES, UNTRUSTED_TICKET])


def tool_prompt(ticket: Ticket) -> str:
    """The user message for the tool calls: the customer id, if any, and the ticket.
    Not the customer record: a tool needs ids, not names or emails."""
    parts = ["Look up what the following ticket needs."]
    if ticket.customer_id:
        parts.append(f"Customer id: {ticket.customer_id}")
    parts.append(f"<ticket>\n{ticket.text}\n</ticket>")
    return "\n".join(parts)
