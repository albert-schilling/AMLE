"""The commands end to end: real graph and SQLite file, only the model is mocked."""

import json
from collections.abc import Callable

import pytest
from helpers import HIGH, TriageFake

from ticket_classifier.cli.tickets import MissingApiKeyError, resume, run
from ticket_classifier.config import Settings, get_settings
from ticket_classifier.knowledge import KnowledgeIndexMissingError
from ticket_classifier.models import Ticket


@pytest.fixture
def settings() -> Settings:
    """Default paths, in ``tmp_path`` as the tests run there."""
    return get_settings()


def tickets(make_ticket: Callable[..., Ticket], triage: TriageFake) -> list[Ticket]:
    """T-1 is urgent, so high priority: it pauses. T-2 is low priority."""
    triage.outcomes["urgent"] = HIGH

    return [make_ticket(id="T-1", text="urgent"), make_ticket(id="T-2", text="hi")]


def saved_results(settings: Settings) -> dict[str, dict]:
    return {r["ticket_id"]: r for r in json.loads(settings.results_path.read_text())}


def test_run_saves_handled_tickets_and_pauses_high_priority(
    settings, triage, make_ticket
):
    batch = run(tickets(make_ticket, triage), settings)

    assert batch.paused == ["T-1"]
    assert list(saved_results(settings)) == ["T-2"]


def test_run_logs_the_pause_and_the_finish(settings, triage, make_ticket):
    run(tickets(make_ticket, triage), settings)

    lines = settings.event_log_file.read_text().splitlines()
    events = {(r["ticket_id"], r["node"], r["event"]) for r in map(json.loads, lines)}
    assert ("T-1", "human_review", "paused") in events
    assert ("T-2", "__end__", "finished") in events


def test_resume_finishes_paused_ticket_and_keeps_others(settings, triage, make_ticket):
    run(tickets(make_ticket, triage), settings)

    classified = resume("T-1", {"approved": True, "note": "Dana takes it"}, settings)

    assert classified.escalation_reason == "Dana takes it"
    results = saved_results(settings)
    assert list(results) == ["T-2", "T-1"]
    assert results["T-1"]["escalated"] is True
    assert triage.call_count == 2  # one per ticket, none on resume


def test_resume_works_without_api_key(settings, triage, make_ticket, monkeypatch):
    run(tickets(make_ticket, triage), settings)
    monkeypatch.setattr(settings, "anthropic_api_key", None)

    classified = resume("T-1", {"approved": False, "note": ""}, settings)

    assert classified.escalated is False


def test_run_without_api_key_raises_before_any_work(
    settings, triage, make_ticket, monkeypatch
):
    monkeypatch.setattr(settings, "anthropic_api_key", None)

    with pytest.raises(MissingApiKeyError):
        run(tickets(make_ticket, triage), settings)

    assert triage.call_count == 0
    assert not settings.checkpoint_path.exists()


def test_run_without_knowledge_index_raises_before_any_work(
    settings, triage, knowledge, make_ticket
):
    knowledge.index_missing = True

    with pytest.raises(KnowledgeIndexMissingError):
        run(tickets(make_ticket, triage), settings)

    assert triage.call_count == 0
    assert knowledge.queries == []
    assert not settings.checkpoint_path.exists()
