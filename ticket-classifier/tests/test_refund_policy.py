"""Who approves a refund: plain values in, an approver out."""

import pytest

from ticket_classifier.policy import refund_approval


@pytest.mark.parametrize(
    ("amount", "past_refunds", "approver"),
    [
        (10.0, 0, "support_lead"),
        (499.99, 2, "support_lead"),
        (500.0, 0, "billing_manager"),  # the limit itself: a billing manager
        (900.0, 0, "billing_manager"),
        (10.0, 3, "billing_manager"),  # a repeat case, however small
    ],
)
def test_the_approver_follows_the_table(amount, past_refunds, approver):
    assert refund_approval(amount, past_refunds).approver == approver


def test_a_repeat_case_names_the_refund_count():
    assert refund_approval(900.0, 4).reason == "4 refunds in the last 90 days"


def test_the_reason_names_the_limit():
    assert refund_approval(20.0, 0).reason == "20.00 euros is below 500 euros"
