"""Who approves a refund. Every refund needs a person; this table only says which.

Numbers from the Week 8 course baseline; they are business decisions, so they live
here, named, not in settings or a prompt.
"""

from dataclasses import dataclass

from ..models import Approver

BILLING_MANAGER_FROM = 500.0
"""From this amount in euros, a billing manager approves; below, a support lead."""

REPEAT_REFUNDS = 3
"""This many refunds in the last 90 days make a repeat case: a billing manager
approves, whatever the amount."""


@dataclass(frozen=True)
class RefundApproval:
    approver: Approver
    reason: str
    """The rule that matched, for the reviewer."""


def refund_approval(amount: float, past_refunds_90d: int) -> RefundApproval:
    """The first rule that matches wins; the order is the policy."""
    if past_refunds_90d >= REPEAT_REFUNDS:
        return RefundApproval(
            "billing_manager", f"{past_refunds_90d} refunds in the last 90 days"
        )
    if amount >= BILLING_MANAGER_FROM:
        return RefundApproval(
            "billing_manager",
            f"{amount:.2f} euros is at or above {BILLING_MANAGER_FROM:.0f} euros",
        )
    return RefundApproval(
        "support_lead", f"{amount:.2f} euros is below {BILLING_MANAGER_FROM:.0f} euros"
    )
