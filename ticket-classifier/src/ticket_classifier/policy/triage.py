"""Rules on triage's answer that the type cannot express. Fixed in code, not asked
of the model again: for a fixed rule, code is cheaper and always right."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from pydantic import JsonValue

from ..models import TicketClassification, ToolCall

ON_THE_WAY = ("processing", "in_transit")
"""Order statuses that mean the customer is still waiting for it."""


@dataclass(frozen=True)
class TriageFix:
    classification: TicketClassification
    rules_applied: tuple[str, ...]
    """The rules that changed the answer; empty if none did."""


def apply_triage_rules(
    classification: TicketClassification,
    tool_calls: Sequence[ToolCall],
    today: date,
) -> TriageFix:
    """Money back is billing; a late order is at least medium."""

    category = classification.category
    priority = classification.priority
    rules_applied: list[str] = []

    if classification.asks_for_refund and category != "billing":
        category = "billing"
        rules_applied.append("money back is billing")

    if priority == "low" and has_late_order(tool_calls, today):
        priority = "medium"
        rules_applied.append("a late order is at least medium")

    fixed = TicketClassification(
        category=category,
        priority=priority,
        asks_for_refund=classification.asks_for_refund,
    )

    return TriageFix(fixed, tuple(rules_applied))


def has_late_order(tool_calls: Sequence[ToolCall], today: date) -> bool:
    return any(is_late(call.result or {}, today) for call in tool_calls)


def is_late(order: Mapping[str, JsonValue], today: date) -> bool:
    """Still on its way, and the estimated delivery is before today."""

    estimated = order.get("estimated_delivery")
    if order.get("status") not in ON_THE_WAY or not isinstance(estimated, str):
        return False

    try:
        return date.fromisoformat(estimated) < today
    except ValueError:
        return False  # not a date: no rule applies
