import json
from pathlib import Path

import psycopg
import pytest
from helpers import HIGH, KeywordEmbedder

from ticket_classifier.cli import main
from ticket_classifier.database import DatabaseNotConfiguredError
from ticket_classifier.knowledge import (
    ChunkSettingResult,
    EmbeddingModelMissingError,
    KnowledgeEvaluation,
    KnowledgeIndexMissingError,
    SearchQuality,
    ThresholdResult,
)
from ticket_classifier.tools import ToolServerUnavailableError

RESUME = ["resume", "T-1", "--approve"]


def saved_ids(results_file: Path) -> list[str]:
    return [result["ticket_id"] for result in json.loads(results_file.read_text())]


def test_run_classifies_the_tickets_in_the_file(triage, results_file, write_tickets):
    tickets = write_tickets([{"id": "T-1", "text": "x"}])

    assert main(["run", str(tickets)]) == 0

    assert saved_ids(results_file) == ["T-1"]


def test_run_uses_tickets_path_setting(
    triage, results_file, write_tickets, monkeypatch
):
    monkeypatch.setenv("TICKETS_PATH", str(write_tickets([{"id": "T-1", "text": "x"}])))

    assert main(["run"]) == 0

    assert saved_ids(results_file) == ["T-1"]


def test_run_returns_1_on_failures(triage, write_tickets):
    triage.outcomes["broken"] = None

    assert main(["run", str(write_tickets([{"id": "T-1", "text": "broken"}]))]) == 1


def test_run_paused_tickets_are_not_failures(triage, write_tickets):
    triage.outcomes["urgent"] = HIGH

    assert main(["run", str(write_tickets([{"id": "T-1", "text": "urgent"}]))]) == 0


def test_run_returns_2_on_invalid_tickets_file(triage, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")

    assert main(["run", str(bad)]) == 2

    assert triage.call_count == 0


def test_run_returns_2_on_missing_tickets_file(triage, tmp_path):
    assert main(["run", str(tmp_path / "missing.json")]) == 2

    assert triage.call_count == 0


def test_run_without_api_key_returns_2(triage, write_tickets, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")

    assert main(["run", str(write_tickets([{"id": "T-1", "text": "x"}]))]) == 2

    assert triage.call_count == 0


def test_resume_returns_2_without_paused_run(triage):
    assert main(["resume", "T-9", "--approve"]) == 2


@pytest.fixture
def tickets_path(write_tickets, monkeypatch) -> None:
    """``run`` without a path reads this one ticket, so argv can be a parameter."""
    monkeypatch.setenv("TICKETS_PATH", str(write_tickets([{"id": "T-1", "text": "x"}])))


@pytest.mark.parametrize("argv", [["run"], RESUME])
@pytest.mark.parametrize(
    "error",
    [
        DatabaseNotConfiguredError("Set DATABASE_URL"),
        psycopg.OperationalError("connection refused"),
        EmbeddingModelMissingError("Run: make kb-index"),
        KnowledgeIndexMissingError("Run: make kb-index"),
    ],
)
def test_ticket_commands_return_2_when_the_knowledge_base_is_not_ready(
    triage, tickets_path, mocker, argv, error
):
    mocker.patch("ticket_classifier.cli.tickets.open_knowledge_base", side_effect=error)

    assert main(argv) == 2

    assert triage.call_count == 0


@pytest.mark.parametrize("argv", [["run"], RESUME])
def test_ticket_commands_return_2_when_the_mcp_server_does_not_start(
    triage, tickets_path, mocker, argv
):
    error = ToolServerUnavailableError("MCP server not available: OSError")
    mocker.patch("ticket_classifier.cli.tickets.open_tools", side_effect=error)

    assert main(argv) == 2

    assert triage.call_count == 0


@pytest.fixture
def kb_documents(monkeypatch, tmp_path) -> Path:
    """One policy document and an empty list of labelled questions."""
    folder = tmp_path / "knowledge_base"
    folder.mkdir()
    (folder / "refunds.md").write_text("Refunds take 5 business days.")
    questions = tmp_path / "questions.json"
    questions.write_text("[]")
    monkeypatch.setenv("KNOWLEDGE_BASE_PATH", str(folder))
    monkeypatch.setenv("KNOWLEDGE_QUESTIONS_PATH", str(questions))

    return folder


@pytest.fixture
def embedder(mocker) -> KeywordEmbedder:
    """The kb commands embed with keywords: no model load, no download."""
    fake = KeywordEmbedder()
    mocker.patch("ticket_classifier.cli.kb.fastembed_embedder", return_value=fake)

    return fake


KB_COMMANDS = [["kb-index"], ["kb-eval"]]


@pytest.mark.parametrize("argv", KB_COMMANDS)
def test_kb_commands_return_2_without_documents(tmp_path, monkeypatch, argv):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("KNOWLEDGE_BASE_PATH", str(empty))

    assert main(argv) == 2


@pytest.mark.parametrize("argv", KB_COMMANDS)
def test_kb_commands_return_2_without_database_url(
    kb_documents, embedder, monkeypatch, argv
):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert main(argv) == 2


@pytest.mark.parametrize("argv", KB_COMMANDS)
def test_kb_commands_return_2_when_the_database_is_down(
    kb_documents, embedder, mocker, argv
):
    mocker.patch(
        "ticket_classifier.cli.kb.open_knowledge_base",
        side_effect=psycopg.OperationalError("connection refused"),
    )

    assert main(argv) == 2


def test_kb_eval_returns_2_without_questions_file(kb_documents, monkeypatch, tmp_path):
    monkeypatch.setenv("KNOWLEDGE_QUESTIONS_PATH", str(tmp_path / "missing.json"))

    assert main(["kb-eval"]) == 2


def test_kb_eval_returns_2_without_embedding_model(kb_documents, mocker):
    mocker.patch(
        "ticket_classifier.cli.kb.fastembed_embedder",
        side_effect=EmbeddingModelMissingError("Run: make kb-index"),
    )

    assert main(["kb-eval"]) == 2


def test_kb_eval_prints_both_tables(mocker, capsys):
    # No seam short of PostgreSQL: the comparison itself is tested elsewhere.
    mocker.patch(
        "ticket_classifier.cli.kb.evaluate_knowledge",
        return_value=KnowledgeEvaluation(
            chunk_settings=[
                ChunkSettingResult(
                    30,
                    0,
                    40,
                    vector=SearchQuality(0.5, 0.75, 0.6),
                    keyword=SearchQuality(0.25, 0.5, 0.3),
                )
            ],
            thresholds=[ThresholdResult(0.6, 0.9, 0.05, 0.5)],
        ),
    )

    assert main(["kb-eval"]) == 0

    out = capsys.readouterr().out
    assert "| 30 | 0 | 40 | 0.50 | 0.75 | 0.60 | 0.25 | 0.50 | 0.30 |" in out
    assert "| 0.60 | 0.90 | 0.05 | 0.50 |" in out
