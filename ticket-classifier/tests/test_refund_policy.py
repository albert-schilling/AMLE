"""Who approves a refund: plain values in, an approver and the rule that matched out."""

import pytest

from ticket_classifier.policy import refund_approval


@pytest.mark.parametrize(
    ("amount", "past_refunds", "approver", "reason"),
    [
        (10.0, 0, "support_lead", "10.00 euros is below 500 euros"),
        (499.99, 2, "support_lead", "499.99 euros is below 500 euros"),
        # The limit itself: a billing manager.
        (500.0, 0, "billing_manager", "500.00 euros is at or above 500 euros"),
        (900.0, 0, "billing_manager", "900.00 euros is at or above 500 euros"),
        # A repeat case, however small.
        (10.0, 3, "billing_manager", "3 refunds in the last 90 days"),
        (900.0, 4, "billing_manager", "4 refunds in the last 90 days"),
    ],
)
def test_the_approver_and_reason_follow_the_table(
    amount, past_refunds, approver, reason
):
    approval = refund_approval(amount, past_refunds)

    assert (approval.approver, approval.reason) == (approver, reason)
