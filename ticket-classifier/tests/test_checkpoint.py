from types import SimpleNamespace

import pytest
from helpers import ALICE, HIGH, REFUND_PASSAGE, WEAK_PASSAGE, retrieved

from ticket_classifier.models import Citation, Reply, Ticket
from ticket_classifier.workflow.checkpoint import (
    CHECKPOINT_SERDE,
    open_checkpointer,
    run_status,
    thread_config,
)

CITED_REPLY = Reply(
    text="Refunds take 5 business days. [1]",
    citations=[Citation(source="refunds.md", ordinal=1, quotes=["5 business days"])],
)


def test_open_checkpointer_creates_the_file(tmp_path):
    path = tmp_path / "out" / "checkpoints.db"

    with open_checkpointer(path) as checkpointer:
        assert checkpointer.get_tuple(thread_config("T-1")) is None

    assert path.exists()


@pytest.mark.parametrize(
    ("interrupts", "next_nodes", "values", "status"),
    [
        ((), (), {}, "new"),
        (("interrupt",), ("human_review",), {"ticket": 1}, "paused"),
        ((), ("triage",), {"ticket": 1}, "unfinished"),
        ((), (), {"ticket": 1}, "finished"),
    ],
    ids=["nothing saved", "waits for a human", "stopped midway", "reached the end"],
)
def test_saved_thread_gets_its_status(interrupts, next_nodes, values, status):
    saved = SimpleNamespace(interrupts=interrupts, next=next_nodes, values=values)

    assert run_status(saved) == status


def test_escalation_request_with_models_survives_the_serializer():
    request = {
        "question": "?",
        "answer_format": {"approved": "bool", "note": "str"},
        "ticket": Ticket(id="T-1", text="x"),
        "customer": ALICE,
        "classification": HIGH,
        "policies": [REFUND_PASSAGE],
        "reply": CITED_REPLY,
    }

    assert (
        CHECKPOINT_SERDE.loads_typed(CHECKPOINT_SERDE.dumps_typed(request)) == request
    )


def test_search_and_reply_survive_the_serializer():
    """Equal only if the tuples load back as tuples, not as lists."""
    state = {
        "ticket": Ticket(id="T-1", text="x"),
        "retrieval": retrieved(REFUND_PASSAGE, weak=[WEAK_PASSAGE], queries=["refund"]),
        "reply": CITED_REPLY,
    }

    assert CHECKPOINT_SERDE.loads_typed(CHECKPOINT_SERDE.dumps_typed(state)) == state
