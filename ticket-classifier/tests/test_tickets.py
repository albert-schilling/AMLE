import json

import pytest
from helpers import REPLY, REPLY_TEXT
from pydantic import ValidationError

from ticket_classifier.models import Category, Priority, ResolvedTicket
from ticket_classifier.storage.tickets import load_tickets, merge_results, save_results


def resolved(
    ticket_id: str, category: Category = "other", priority: Priority = "low"
) -> ResolvedTicket:
    return ResolvedTicket(
        ticket_id=ticket_id, category=category, priority=priority, reply=REPLY
    )


def test_tickets_load_from_the_file(write_tickets):
    path = write_tickets([{"id": "T-1", "text": "x"}])

    tickets = load_tickets(path)

    assert [t.id for t in tickets] == ["T-1"]


def test_a_file_without_valid_json_is_rejected(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{not json")

    with pytest.raises(ValidationError):
        load_tickets(path)


def test_saving_creates_the_folder(tmp_path):
    path = tmp_path / "nested" / "results.json"

    save_results([resolved("T-1")], path)

    assert json.loads(path.read_text()) == [
        {
            "ticket_id": "T-1",
            "customer_id": None,
            "category": "other",
            "priority": "low",
            "reply": {"text": REPLY_TEXT, "citations": []},
            "escalated": False,
            "escalation_reason": None,
        }
    ]


def test_merging_replaces_the_same_id_and_keeps_the_others(tmp_path):
    path = tmp_path / "results.json"
    save_results([resolved("T-1"), resolved("T-2")], path)

    merge_results([resolved("T-2", "billing", "high")], path)

    saved = json.loads(path.read_text())
    assert [(r["ticket_id"], r["category"]) for r in saved] == [
        ("T-1", "other"),
        ("T-2", "billing"),
    ]


def test_merging_without_a_saved_file_saves_the_new_results(tmp_path):
    path = tmp_path / "results.json"

    merge_results([resolved("T-1")], path)

    assert [r["ticket_id"] for r in json.loads(path.read_text())] == ["T-1"]
