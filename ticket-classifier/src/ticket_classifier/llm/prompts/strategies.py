"""How hard to search the knowledge base for a ticket."""

from ...models import Ticket
from .common import UNTRUSTED_TICKET

STRATEGY_ROLE = (
    "You decide how hard to search a knowledge base of company support policies "
    "before a support ticket is answered."
)

STRATEGIES = (
    "Strategies: direct if the ticket asks nothing a policy answers (thanks, a "
    "confirmation, a greeting, the problem is solved); retrieve if it asks one clear "
    "policy question in plain words, e.g. 'How long do refunds take?'; iterative for "
    "everything else: vague, emotional, several topics, or about the customer's own "
    "account or order. When unsure, choose iterative."
)

STRATEGY_SYSTEM_PROMPT = " ".join([STRATEGY_ROLE, STRATEGIES, UNTRUSTED_TICKET])


def strategy_prompt(ticket: Ticket) -> str:
    """The user message that asks for a strategy: only the ticket."""
    return "\n".join(
        [
            "Choose the strategy for the following ticket.",
            f"<ticket>\n{ticket.text}\n</ticket>",
        ]
    )
