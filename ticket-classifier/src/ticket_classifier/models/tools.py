"""Calls to tools from connected services (MCP), made for one ticket, and the
refunds a person has to approve."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, JsonValue, model_validator

Approver = Literal["support_lead", "billing_manager"]
"""Who may approve a refund; ``policy/refunds.py`` decides which one."""


class RefundOrder(BaseModel):
    """A refund of an amount on an order: what a person approves and the order
    server pays."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    order_id: str

    amount: float
    """Euros."""

    def matches(self, order_id: str, amount: float) -> bool:
        """The same refund: same order, same amount to the cent."""
        return self.order_id == order_id and round(self.amount, 2) == round(amount, 2)

    def request_id(self, ticket_id: str) -> str:
        """The id the order server pays at most once: this ticket, this order, this
        amount. A retry of the ticket gets the same id; another ticket does not."""
        return f"{ticket_id}:{self.order_id}:{self.amount:.2f}"


class RefundRequest(RefundOrder):
    """A refund the model asked for, checked against the order, waiting for a
    person. ``amount`` is never more than what is left of ``amount_paid``."""

    amount_paid: float
    """What the customer paid for the order, from the order system."""

    refunded_before: float
    """What was refunded for the order already, e.g. for an earlier ticket: the
    reviewer checks it is not the same complaint twice."""

    approver: Approver

    reason: str
    """The policy rule that chose the approver, for the reviewer."""

    def order(self) -> RefundOrder:
        """The refund itself, without what the reviewer needed to decide."""
        return RefundOrder(order_id=self.order_id, amount=self.amount)


class Block(BaseModel):
    """Why a pre-hook stopped a tool call before it ran."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    reason: str
    """Sent to the model; names no customer data."""

    refund: RefundRequest | None = None
    """Set when a person can approve the call; None when it is refused outright."""


class ToolCall(BaseModel):
    """One tool call and what came back: a result, an error, or a block, exactly
    one of them."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    name: str
    """The tool's name as the server publishes it, e.g. ``get_order_status``."""

    arguments: dict[str, JsonValue]
    """What the model passed. Can quote the ticket: never exported."""

    result: dict[str, JsonValue] | None = None
    """The tool's answer. "Not found" is a result too, e.g. ``{"found": false}``."""

    error: str | None = None
    """Why the call failed: raised by the tool, unknown tool, timeout, server gone.
    Can quote data: never exported."""

    blocked: Block | None = None
    """A pre-hook stopped the call: the tool never ran."""

    @model_validator(mode="after")
    def one_outcome(self) -> Self:
        """Exactly one of result, error and blocked."""
        outcomes = [self.result, self.error, self.blocked]
        if sum(outcome is not None for outcome in outcomes) != 1:
            raise ValueError("a tool call has one of result, error or blocked")
        return self


class ToolUse(BaseModel):
    """What ``use_tools`` looked up for the ticket; empty before it ran, or when no
    server is connected."""

    model_config = ConfigDict(frozen=True, use_attribute_docstrings=True)

    calls: tuple[ToolCall, ...] = ()
    """In the order they were made."""

    @property
    def errors(self) -> int:
        return sum(call.error is not None for call in self.calls)

    @property
    def blocked(self) -> int:
        return sum(call.blocked is not None for call in self.calls)

    @property
    def refund_requests(self) -> tuple[RefundRequest, ...]:
        """The refunds waiting for a person, each once, in the order asked."""

        requests: list[RefundRequest] = []
        for call in self.calls:
            refund = call.blocked.refund if call.blocked else None
            if refund is None:
                continue

            asked_before = any(
                known.matches(refund.order_id, refund.amount) for known in requests
            )
            if not asked_before:
                requests.append(refund)

        return tuple(requests)
