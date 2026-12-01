import pytest
from pydantic import TypeAdapter, ValidationError

from ticket_classifier.models import (
    ClassifiedTicket,
    EscalatedTicket,
    ResolvedTicket,
    Retrieval,
    RetrievalResult,
    TicketClassification,
)

RESULT = TypeAdapter(ClassifiedTicket)
REPLY = {"text": "Hi", "citations": []}
FIELDS = {
    "ticket_id": "T-1",
    "category": "billing",
    "priority": "high",
    "reply": REPLY,
}


def test_classification_rejects_extra_fields():
    with pytest.raises(ValidationError):
        TicketClassification(
            category="billing", priority="low", asks_for_refund=False, reason="x"
        )


def test_result_union_picks_the_type_from_escalated():
    escalated = {**FIELDS, "escalated": True, "escalation_reason": "Dana"}
    resolved = {**FIELDS, "escalated": False}

    assert isinstance(RESULT.validate_python(escalated), EscalatedTicket)
    assert isinstance(RESULT.validate_python(resolved), ResolvedTicket)


NO_REASON = {**FIELDS, "escalated": True}
REASON_BUT_NOT_ESCALATED = {**FIELDS, "escalated": False, "escalation_reason": "x"}
NO_CLASSIFICATION = {
    "ticket_id": "T-1",
    "reply": REPLY,
    "escalated": True,
    "escalation_reason": "x",
}
NO_REPLY = {"ticket_id": "T-1", "category": "billing", "priority": "low"}


@pytest.mark.parametrize(
    "row", [NO_REASON, REASON_BUT_NOT_ESCALATED, NO_CLASSIFICATION, NO_REPLY]
)
def test_impossible_results_are_rejected(row):
    with pytest.raises(ValidationError):
        RESULT.validate_python(row)


RESULT_OF_A_SEARCH = RetrievalResult(passages=(), weak=(), min_score=0.65)


@pytest.mark.parametrize(
    "fields",
    [{"result": RESULT_OF_A_SEARCH}, {"queries": ("refund",), "ok": True}],
    ids=["result without query", "verdict without result"],
)
def test_search_steps_out_of_order_are_rejected(fields):
    with pytest.raises(ValidationError):
        Retrieval(**fields)


def test_next_query_clears_the_result_and_verdict_of_the_previous_one():
    judged = (
        Retrieval(queries=("refund",)).with_result(RESULT_OF_A_SEARCH).judged(False)
    )

    assert judged.with_query("refund policy") == Retrieval(
        queries=("refund", "refund policy")
    )


@pytest.mark.parametrize(
    ("ok", "attempts", "can_reword"),
    [(True, 1, False), (False, 1, True), (False, 3, False)],
    ids=["ok", "weak with attempts left", "weak and attempts spent"],
)
def test_can_reword_only_a_weak_result_with_attempts_left(ok, attempts, can_reword):
    retrieval = Retrieval(
        queries=("query",) * attempts, result=RESULT_OF_A_SEARCH, ok=ok
    )

    assert retrieval.can_reword(max_attempts=3) is can_reword


def test_cannot_reword_before_the_verdict():
    assert not Retrieval(queries=("query",), result=RESULT_OF_A_SEARCH).can_reword(3)


def test_direct_retrieval_with_a_query_is_rejected():
    with pytest.raises(ValidationError):
        Retrieval(strategy="direct", queries=("refund",))


@pytest.mark.parametrize(
    ("strategy", "limit"), [("retrieve", 1), ("iterative", 3), ("direct", 3)]
)
def test_attempt_limit_per_strategy(strategy, limit):
    assert Retrieval(strategy=strategy).attempt_limit(max_attempts=3) == limit


def test_each_step_keeps_the_strategy():
    retrieval = (
        Retrieval()
        .with_strategy("retrieve")
        .with_query("refund")
        .with_result(RESULT_OF_A_SEARCH)
        .judged(False)
    )

    assert retrieval.strategy == "retrieve"


def test_classification_needs_the_refund_answer():
    with pytest.raises(ValidationError):
        TicketClassification(category="billing", priority="low")
