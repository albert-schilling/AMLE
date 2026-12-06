"""What the graph carries and saves in checkpoints."""

from typing import Annotated, Literal, NotRequired, TypedDict

from pydantic import BaseModel, Field

from .domain import Customer, Ticket, TicketClassification
from .knowledge import KnowledgePassage
from .memory import Recall
from .reply import Reply
from .retrieval import Retrieval
from .tools import RefundOrder, RefundRequest, ToolCall, ToolUse


class NotEscalated(BaseModel):
    escalated: Literal[False] = False


class Escalated(BaseModel):
    escalated: Literal[True] = True
    escalation_reason: str


Escalation = Annotated[NotEscalated | Escalated, Field(discriminator="escalated")]


class TicketUpdate(TypedDict, total=False):
    """What a node returns: only the keys it writes. All keys may be missing."""

    customer: Customer | None
    """None: no id, unknown, or unreadable."""

    recalled: Recall
    """The customer's earlier tickets that fit this one: background for the reply."""

    tool_use: ToolUse
    """Data looked up with tools from connected services, for triage and the reply."""

    retrieval: Retrieval
    """Queries, latest result and verdict."""

    classification: TicketClassification

    reply: Reply
    """Draft with cited policies, for a person to send."""

    escalation: Escalation

    refunds_to_issue: tuple[RefundOrder, ...]
    """What the reviewer approved: the requested refunds, the one they entered, or
    none. Missing without review."""

    refunds: tuple[ToolCall, ...]
    """The approved refunds, issued after the review: paid, skipped as already
    paid, or failed."""

    memory_written: bool
    """False: the ticket had no customer id, or its memory was already there."""


class TicketState(TicketUpdate):
    """One ticket's run. ``initial_state`` gives the first keys; nodes add the rest.

    A TypedDict has no defaults: a key that no node has written yet is missing.
    """

    ticket: Ticket


def initial_state(ticket: Ticket) -> TicketState:
    """What a new run starts with: the ticket, nothing recalled or looked up, no
    query yet."""
    return TicketState(
        ticket=ticket, recalled=Recall(), tool_use=ToolUse(), retrieval=Retrieval()
    )


class EscalationRequest(TypedDict):
    """What a paused ticket shows the reviewer: the value passed to ``interrupt()``."""

    question: str
    answer_format: dict[str, str]
    ticket: Ticket
    customer: Customer | None
    classification: TicketClassification
    policies: list[KnowledgePassage]
    """The passages triage saw, best first. A list: in a plain dict, msgpack loads a
    tuple back as a list."""

    reply: Reply
    """The draft; its citations name the policies it uses."""

    refunds: list[RefundRequest]
    """Refunds waiting for approval; empty if none was asked for."""


class RefundEntry(TypedDict):
    """A refund a reviewer enters by hand; checked like one the model asked for."""

    order_id: str
    amount: float


class HumanAnswer(TypedDict):
    """A person's answer to a paused ticket: the return value of ``interrupt()``."""

    approved: bool  # True: a human takes over the ticket
    note: str
    refund_approved: NotRequired[bool]  # True: issue the refunds; missing: False
    refund: NotRequired[
        RefundEntry
    ]  # a refund the reviewer enters, e.g. one not requested
