"""The refund guard: no money moves unless a person approved this exact refund.

``issue_refund`` is the only tool with an effect. The guard, a pre-hook, owns the
checks and the approval; the tool on the order server owns paying at most once.
"""

from collections.abc import Callable, Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from ..config import get_settings
from ..models import Block, Customer, RefundOrder, RefundRequest
from ..policy import refund_approval
from .hooks import HookedTools, Hooks, PreHook, Tools, audit_hook

REFUND_TOOL = "issue_refund"
ORDER_TOOL = "get_order_status"

NOT_FOUND = "the order was not found for this customer"

OrderLookup = Callable[[str], dict[str, JsonValue] | None]
"""An order's record by id; None if the lookup failed."""


class RefundArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str
    amount: float = Field(gt=0)
    request_id: str | None = None
    """Filled in by ``issue_refunds``, never by the model."""


class PaidOrder(BaseModel):
    """The facts of an order the guard checks a refund against."""

    found: Literal[True]
    customer_id: str
    amount_paid: float
    refunded: float
    """Refunded for the order so far."""

    @property
    def left(self) -> float:
        return self.amount_paid - self.refunded


def refund_guard(
    customer: Customer | None,
    look_up_order: OrderLookup,
    approved: Sequence[RefundOrder] = (),
) -> PreHook:
    """A pre-hook for one ticket. Other tools pass untouched.

    A refund is refused outright without a known customer, for an order that is
    not this customer's, or above what is left of the amount paid. A valid one waits
    for approval, unless it is among ``approved``.
    """

    def hook(name: str, arguments: dict[str, JsonValue]) -> Block | None:
        if name != REFUND_TOOL:
            return None

        try:
            refund = RefundArguments.model_validate(arguments)
        except ValidationError:
            return refused("it needs an order id and a positive amount")

        if customer is None:
            return refused("the ticket has no known customer")

        try:
            order = PaidOrder.model_validate(look_up_order(refund.order_id))
        except ValidationError:
            return refused(NOT_FOUND)

        # Same words as not found: do not tell whose order it is.
        if order.customer_id != customer.id:
            return refused(NOT_FOUND)

        if refund.amount > order.left:
            return refused(
                f"{refund.amount:.2f} euros is more than the {order.left:.2f} euros "
                f"left of the {order.amount_paid:.2f} euros paid"
            )

        if any(known.matches(refund.order_id, refund.amount) for known in approved):
            return None

        return waits_for_approval(refund, order, customer)

    return hook


def waits_for_approval(
    refund: RefundArguments, order: PaidOrder, customer: Customer
) -> Block:
    """A valid refund, blocked with what the reviewer needs to approve it."""

    approval = refund_approval(refund.amount, customer.past_refunds_90d)
    request = RefundRequest(
        order_id=refund.order_id,
        amount=refund.amount,
        amount_paid=order.amount_paid,
        refunded_before=order.refunded,
        approver=approval.approver,
        reason=approval.reason,
    )

    return Block(
        reason=(
            "Refund not issued yet: it waits for a person's approval. Do not "
            "retry; tell the customer a person will review it."
        ),
        refund=request,
    )


def refused(why: str) -> Block:
    return Block(reason=f"Refund refused: {why}. Do not retry.")


def order_lookup(tools: Tools) -> OrderLookup:
    """Look orders up with the order server's own tool, past the hooks."""

    def look_up(order_id: str) -> dict[str, JsonValue] | None:
        return tools.call(ORDER_TOOL, {"order_id": order_id}).result

    return look_up


def guarded_tools(
    tools: Tools,
    customer: Customer | None,
    record: Callable[[dict[str, Any]], None],
    approved: Sequence[RefundOrder] = (),
) -> HookedTools:
    """The tools for one ticket: refunds guarded, every call recorded. Without
    ``REFUNDS_ENABLED``, ``issue_refund`` is hidden."""

    hooks = Hooks(
        pre=(refund_guard(customer, order_lookup(tools), approved),),
        post=(audit_hook(record),),
    )
    hidden = frozenset() if get_settings().refunds_enabled else frozenset({REFUND_TOOL})
    # The model never sees the request id: issue_refunds sets it.
    filled = {REFUND_TOOL: frozenset({"request_id"})}

    return HookedTools(tools, hooks, hidden, filled)
