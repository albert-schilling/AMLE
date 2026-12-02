"""The commands end to end: real graph and SQLite file, only the model is mocked."""

import json

import pytest
from helpers import HIGH

from ticket_classifier.cli.tickets import MissingApiKeyError, resume, run
from ticket_classifier.config import get_settings
from ticket_classifier.knowledge import KnowledgeIndexMissingError


@pytest.fixture
def settings(monkeypatch, tmp_path, results_file):
    monkeypatch.setenv("CHECKPOINT_PATH", str(tmp_path / "out" / "checkpoints.db"))
    monkeypatch.setenv("GRAPH_PATH", str(tmp_path / "out" / "graph.mmd"))
    monkeypatch.setenv("EVENT_LOG_FILE", str(tmp_path / "out" / "events.jsonl"))
    get_settings.cache_clear()
    return get_settings()


@pytest.fixture
def triage(triage):
    """The shared triage fake, plus: an urgent ticket is high priority."""

    triage.outcomes["urgent"] = HIGH

    return triage


def tickets(make_ticket):
    return [make_ticket(id="T-1", text="urgent"), make_ticket(id="T-2", text="hi")]


def saved_results(settings):
    return {r["ticket_id"]: r for r in json.loads(settings.results_path.read_text())}


def test_run_saves_handled_tickets_and_pauses_high_priority(
    settings, triage, make_ticket
):
    batch = run(tickets(make_ticket), settings)

    assert batch.paused == ["T-1"]
    assert list(saved_results(settings)) == ["T-2"]
    assert settings.graph_path.exists()
    events_log = [
        json.loads(line) for line in settings.event_log_file.read_text().splitlines()
    ]
    events = {(r["ticket_id"], r["node"], r["event"]) for r in events_log}
    assert ("T-1", "human_review", "paused") in events
    assert ("T-2", "__end__", "finished") in events


def test_resume_finishes_paused_ticket_and_keeps_others(settings, triage, make_ticket):
    run(tickets(make_ticket), settings)

    classified = resume("T-1", {"approved": True, "note": "Dana takes it"}, settings)

    assert classified.escalation_reason == "Dana takes it"
    results = saved_results(settings)
    assert list(results) == ["T-2", "T-1"]
    assert results["T-1"]["escalated"] is True
    assert triage.call_count == 2  # one per ticket, none on resume


def test_resume_works_without_api_key(settings, triage, make_ticket, monkeypatch):
    run(tickets(make_ticket), settings)
    monkeypatch.setattr(settings, "anthropic_api_key", None)

    classified = resume("T-1", {"approved": False, "note": ""}, settings)

    assert classified.escalated is False


def test_run_without_api_key_raises_before_any_work(
    settings, triage, make_ticket, monkeypatch
):
    monkeypatch.setattr(settings, "anthropic_api_key", None)

    with pytest.raises(MissingApiKeyError):
        run(tickets(make_ticket), settings)
    assert triage.call_count == 0
    assert not settings.checkpoint_path.exists()


def test_run_without_knowledge_index_raises_before_any_work(
    settings, triage, knowledge, make_ticket
):
    knowledge.index_missing = True

    with pytest.raises(KnowledgeIndexMissingError):
        run(tickets(make_ticket), settings)
    assert triage.call_count == 0
    assert knowledge.queries == []
    assert not settings.checkpoint_path.exists()
