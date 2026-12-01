"""The tool-use call: look up data from connected services before triage."""

from ...models import Ticket
from .common import UNTRUSTED_TICKET

TOOL_ROLE = (
    "You call tools for a customer support ticket before it is classified and "
    "answered: look up the data it needs, and make the requests it asks for when a "
    "tool makes them (e.g. a refund). Do not answer the ticket."
)

TOOL_RULES = (
    "Call a tool when the ticket needs data it provides, e.g. the status of an order "
    "the ticket names. Use only values written in the ticket or given as the "
    "customer id; never guess an argument. If no tool fits, call none. Calling a "
    "tool with an effect, such as a refund, does not do it: the call files a "
    "request that a person approves or declines. So when the ticket asks for "
    "something such a tool does, call it, even if you doubt the request. A call "
    "can come back blocked: never retry it. When you have made the calls the "
    "ticket needs, reply with the single word: done."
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
