import importlib.util
import json
import logging
import os
import sqlite3
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import psycopg
import pydantic_ai.models
import pytest
from helpers import (
    ALICE,
    ORDERS,
    FakeKnowledge,
    FakeMemory,
    FakeTools,
    KeywordEmbedder,
    TriageFake,
    always,
    echo_query,
    in_memory_connect,
    reply_message,
)
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from ticket_classifier.config import get_settings
from ticket_classifier.models import Ticket
from ticket_classifier.nodes.context import WorkflowContext
from ticket_classifier.observability.logging_config import (
    HANDLER_NAME,
    QUIET_LOGGERS,
    WARNING_LOGGERS,
)
from ticket_classifier.storage import customers
from ticket_classifier.tools.mcp_tools import McpTools
from ticket_classifier.tools.session import open_session

# No test reaches a real model: a request raises instead.
pydantic_ai.models.ALLOW_MODEL_REQUESTS = False

ORDER_SERVER_PATH = Path(__file__).parent.parent / "services" / "order_status_server.py"

CUSTOMERS = {ALICE.id: ALICE.model_dump(mode="json")}


@pytest.fixture(autouse=True)
def _isolated_settings(monkeypatch, tmp_path):
    """Keep tests independent of the developer's real .env and API key.

    Relative default paths (``output/...``) land in ``tmp_path`` too.
    """
    monkeypatch.chdir(tmp_path)  # so no .env is picked up
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    get_settings.cache_clear()
    customers.load_customers.cache_clear()
    yield
    get_settings.cache_clear()
    customers.load_customers.cache_clear()


@pytest.fixture(autouse=True)
def _restore_logging() -> Iterator[None]:
    """Undo ``configure_logging``, which every ``main()`` runs: close the handlers it
    added to the root logger and put back the levels it set.

    Only our handlers are removed: pytest adds and removes its own per test phase.
    """
    names = ["", *QUIET_LOGGERS, *WARNING_LOGGERS]  # "" is the root logger
    levels = {name: logging.getLogger(name).level for name in names}

    yield

    root = logging.getLogger()
    for handler in root.handlers[:]:
        if handler.get_name() == HANDLER_NAME:
            root.removeHandler(handler)
            handler.close()
    for name, level in levels.items():
        logging.getLogger(name).setLevel(level)


@pytest.fixture
def make_ticket():
    def _make(customer_id="1001", text="Test ticket", id="T-1"):
        return Ticket(id=id, customer_id=customer_id, text=text)

    return _make


@pytest.fixture
def customers_file(monkeypatch, tmp_path):
    path = tmp_path / "customers.json"
    path.write_text(json.dumps(CUSTOMERS))
    monkeypatch.setenv("CUSTOMERS_PATH", str(path))
    return path


@pytest.fixture
def results_file(monkeypatch, tmp_path):
    path = tmp_path / "out" / "results.json"
    monkeypatch.setenv("RESULTS_PATH", str(path))
    return path


@pytest.fixture
def write_tickets(tmp_path):
    def _write(tickets):
        path = tmp_path / "tickets.json"
        path.write_text(json.dumps(tickets))
        return path

    return _write


@pytest.fixture
def knowledge(mocker):
    """A fake knowledge base, also used by the commands instead of PostgreSQL, and
    a keyword embedder instead of the local model."""
    fake = FakeKnowledge()
    mocker.patch(
        "ticket_classifier.cli.tickets.fastembed_embedder",
        return_value=KeywordEmbedder(),
    )
    opened = mocker.patch("ticket_classifier.cli.tickets.open_knowledge_base")
    opened.return_value.__enter__.return_value = fake
    return fake


@pytest.fixture
def memory(mocker):
    """A fresh, empty fake memory store, also used by the commands."""
    fake = FakeMemory()
    opened = mocker.patch("ticket_classifier.cli.tickets.open_memory_store")
    opened.return_value.__enter__.return_value = fake
    return fake


@pytest.fixture
def tools(mocker):
    """A fake tool provider with no tools, also used by the commands: no MCP server,
    no tool call. Add answers (``tools.answers["name"] = {...}``) to offer a tool."""
    fake = FakeTools()
    opened = mocker.patch("ticket_classifier.cli.tickets.open_tools")
    opened.return_value.__enter__.return_value = fake
    return fake


@pytest.fixture
def tool_api(mocker):
    """The tool-use call's ``messages.create``; set ``side_effect`` to script it."""
    client = mocker.patch("ticket_classifier.llm.tool_use.get_client").return_value
    return client.messages.create


@pytest.fixture
def query_writer(mocker):
    """The search query is the ticket text, also in the commands: no model call."""
    mocker.patch("ticket_classifier.cli.tickets.write_query", echo_query)
    return echo_query


@pytest.fixture
def private_query_writer(mocker):
    """Queries that must never be exported: "private query 0", "private query 1", ..."""
    mocker.patch(
        "ticket_classifier.cli.tickets.write_query",
        lambda ticket, retrieval: f"private query {retrieval.attempts}",
    )


@pytest.fixture
def strategy_chooser(mocker):
    """Every ticket searches iteratively, also in the commands: no model call."""
    chooser = always("iterative")
    mocker.patch("ticket_classifier.cli.tickets.choose_strategy", chooser)
    return chooser


@pytest.fixture
def workflow_context(knowledge, memory, tools, query_writer, strategy_chooser):
    return WorkflowContext(
        knowledge=knowledge,
        memory=memory,
        tools=tools,
        write_query=query_writer,
        choose_strategy=strategy_chooser,
    )


@pytest.fixture
def reply_api(mocker):
    """Mock the reply call: ``messages.create`` answers ``reply_message()``.

    Set ``reply_api.return_value`` for another answer.
    """
    client = mocker.patch("ticket_classifier.llm.replies.get_client")
    create = client.return_value.messages.create
    create.return_value = reply_message()
    return create


@pytest.fixture
def triage(
    mocker,
    customers_file,
    knowledge,
    memory,
    tools,
    query_writer,
    strategy_chooser,
    reply_api,
):
    """Fake the triage model; returns the ``TriageFake`` to set outcomes and count
    calls.

    Every graph run needs the knowledge base, the memory store, the tools, the query
    writer, the strategy chooser and the reply call too, so this brings their fakes.

    The ticket text picks the outcome via ``triage.outcomes[text]``, default ``LOW``;
    see ``TriageFake``.
    """
    fake = TriageFake()
    mocker.patch("ticket_classifier.llm.triage.anthropic_model", fake.model)
    return fake


# The global tracer provider can be set only once per process, so all tests share
# one in-memory exporter; the fixture empties it per test.
SPAN_EXPORTER = InMemorySpanExporter()


@pytest.fixture
def finished_spans():
    """Spans our code ended during the test, oldest first."""
    if not isinstance(trace.get_tracer_provider(), TracerProvider):
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(SPAN_EXPORTER))
        trace.set_tracer_provider(provider)
    SPAN_EXPORTER.clear()
    yield SPAN_EXPORTER.get_finished_spans
    SPAN_EXPORTER.clear()


@pytest.fixture
def knowledge_db():
    """A connection to the test database. Everything is rolled back afterwards.

    Skips unless TEST_DATABASE_URL is set, see ``make test-db``.
    """
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("needs TEST_DATABASE_URL, run make test-db")
    with psycopg.connect(url) as connection:
        yield connection
        connection.rollback()


@pytest.fixture
def refunds_enabled(monkeypatch):
    """``issue_refund`` is offered to the model."""
    monkeypatch.setenv("REFUNDS_ENABLED", "true")
    get_settings.cache_clear()


@pytest.fixture
def order_server() -> Iterator[McpTools]:
    """The real order server in memory, with ``ORDERS`` and its ledger in memory."""
    spec = importlib.util.spec_from_file_location("order_server", ORDER_SERVER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # The in-memory server runs in the portal's thread.
    ledger = sqlite3.connect(":memory:", check_same_thread=False)
    server = module.build_server(ORDERS, ledger)

    with open_session(in_memory_connect(server, timedelta(seconds=5))) as tools:
        yield tools
