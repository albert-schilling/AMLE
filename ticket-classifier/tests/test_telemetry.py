import io
import json
import logging
import os
from collections.abc import Iterator
from unittest.mock import MagicMock

import psycopg
import pytest
from helpers import HIGH, done, reply_message, tool_turn
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.sdk._logs.export import (
    ConsoleLogRecordExporter,
    InMemoryLogRecordExporter,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

from ticket_classifier.cli import main
from ticket_classifier.config import Settings
from ticket_classifier.llm.client import get_client
from ticket_classifier.models import KnowledgePassage
from ticket_classifier.observability.logs import (
    APP_LOGGER,
    EXPORT_LOG,
    OTEL_HANDLER_NAME,
    attach_log_handler,
    get_loggers,
)
from ticket_classifier.observability.otel import (
    TelemetrySetupError,
    configure_telemetry,
    log_exporter,
)
from ticket_classifier.observability.spans import ticket_span
from ticket_classifier.tools import ToolServerUnavailableError


@pytest.fixture
def tracer_provider(mocker) -> TracerProvider:
    """The provider TraceVerde would set up, never made global."""
    provider = TracerProvider()
    mocker.patch("opentelemetry.trace.get_tracer_provider", return_value=provider)

    return provider


@pytest.fixture
def attach_handler(mocker) -> MagicMock:
    """``attach_log_handler`` as ``configure_telemetry`` calls it, mocked."""
    return mocker.patch("ticket_classifier.observability.otel.attach_log_handler")


@pytest.fixture
def instrument(mocker, tracer_provider, attach_handler) -> MagicMock:
    """The TraceVerde call, mocked: no global OTel providers or handlers in tests."""
    mocker.patch.dict(os.environ)  # restores env vars written by the code

    return mocker.patch("genai_otel.instrument")


def test_disabled_starts_nothing_and_leaves_env_alone(instrument):
    before = dict(os.environ)

    configure_telemetry(Settings())

    instrument.assert_not_called()
    assert dict(os.environ) == before


def test_enabled_hands_settings_to_sdk_before_instrumenting(instrument, monkeypatch):
    monkeypatch.setenv("OTEL_ENABLED", "true")
    monkeypatch.setenv("OTEL_SERVICE_NAME", "classifier-test")
    seen = {}
    instrument.side_effect = lambda: seen.update(os.environ)

    configure_telemetry(Settings())

    instrument.assert_called_once()
    assert seen["OTEL_SERVICE_NAME"] == "classifier-test"
    assert seen["OTEL_EXPORTER_OTLP_ENDPOINT"] == "http://localhost:4318"


def test_empty_endpoint_is_kept_for_console_output(instrument, monkeypatch):
    monkeypatch.setenv("OTEL_ENABLED", "true")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")

    configure_telemetry(Settings())

    assert os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] == ""


def test_resource_attributes_keep_ours_and_add_version(instrument, monkeypatch):
    monkeypatch.setenv("OTEL_ENABLED", "true")
    monkeypatch.setenv("OTEL_RESOURCE_ATTRIBUTES", "deployment.environment.name=ci")

    configure_telemetry(Settings())

    attributes = dict(
        pair.split("=") for pair in os.environ["OTEL_RESOURCE_ATTRIBUTES"].split(",")
    )
    assert attributes["deployment.environment.name"] == "ci"
    assert attributes["service.version"]


@pytest.mark.parametrize(
    ("name", "asked", "kept"),
    [
        ("GENAI_ENABLE_CONTENT_CAPTURE", "true", "false"),
        ("TRACEVERDE_TELEMETRY", "true", "false"),
        (
            "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT",
            "SPAN_ONLY",
            "NO_CONTENT",
        ),
    ],
)
def test_privacy_settings_win_over_the_environment(
    instrument, monkeypatch, name, asked, kept
):
    monkeypatch.setenv("OTEL_ENABLED", "true")
    monkeypatch.setenv(name, asked)

    configure_telemetry(Settings())

    assert os.environ[name] == kept


@pytest.fixture
def exported_logs():
    """Our logger's records, exported in memory; the handler is removed afterwards."""
    app_logger = logging.getLogger(APP_LOGGER)
    saved = app_logger.handlers[:]
    exporter = InMemoryLogRecordExporter()
    provider = attach_log_handler(exporter, Resource.create({"service.name": "test"}))

    def finished():
        provider.force_flush()
        return [data.log_record for data in exporter.get_finished_logs()]

    yield finished
    app_logger.handlers[:] = saved
    provider.shutdown()


def test_log_record_carries_trace_and_span_of_current_span(exported_logs):
    tracer = TracerProvider().get_tracer("test")
    with tracer.start_as_current_span("triage") as span:
        logging.getLogger("ticket_classifier.runner").warning(
            "calling model", extra=EXPORT_LOG
        )

    (record,) = exported_logs()
    assert record.body == "calling model"
    assert record.trace_id == span.get_span_context().trace_id
    assert record.span_id == span.get_span_context().span_id


def test_extra_fields_become_log_attributes(exported_logs):
    logging.getLogger("ticket_classifier.runner").warning(
        "paused", extra={"ticket_id": "T-3", **EXPORT_LOG}
    )

    (record,) = exported_logs()
    assert record.attributes["ticket_id"] == "T-3"


def test_other_libraries_logs_are_not_exported(exported_logs):
    logging.getLogger("opentelemetry.exporter").warning(
        "export failed", extra=EXPORT_LOG
    )
    logging.getLogger("anthropic").warning("retrying", extra=EXPORT_LOG)

    assert exported_logs() == []


def test_attaching_twice_keeps_one_handler(exported_logs):
    attach_log_handler(InMemoryLogRecordExporter(), Resource.create({}))
    attach_log_handler(InMemoryLogRecordExporter(), Resource.create({}))

    handlers = logging.getLogger(APP_LOGGER).handlers
    assert [h.get_name() for h in handlers].count(OTEL_HANDLER_NAME) == 1


def test_log_inside_ticket_span_gets_ticket_ids(exported_logs):
    log = logging.getLogger("ticket_classifier.runner")
    with ticket_span("T-3", "run", thread_id="T-3"):
        log.warning("inside", extra=EXPORT_LOG)
    log.warning("outside", extra=EXPORT_LOG)

    inside, outside = exported_logs()
    assert inside.attributes["ticket_id"] == "T-3"
    assert inside.attributes["thread_id"] == "T-3"
    assert "ticket_id" not in outside.attributes


def test_ticket_ids_are_cleared_after_an_error(exported_logs):
    log = logging.getLogger("ticket_classifier.runner")
    with pytest.raises(ValueError), ticket_span("T-3", "run", thread_id="T-3"):
        raise ValueError("boom")
    log.warning("after", extra=EXPORT_LOG)

    (record,) = exported_logs()
    assert "ticket_id" not in record.attributes


def test_debug_lines_are_not_exported(exported_logs, caplog):
    caplog.set_level(logging.DEBUG, logger=APP_LOGGER)  # restored after the test
    logging.getLogger("ticket_classifier.runner").debug("whole state", extra=EXPORT_LOG)

    assert exported_logs() == []


PRIVATE_TEXTS = (
    "private order",
    "private memory",
    "private query",
    "private ticket text",
    "private reviewer note",
    "private policy",
    "private reply",
    "alice@",
)


def test_run_and_resume_export_no_ticket_customer_policy_query_or_reply_text(
    triage,
    knowledge,
    memory,
    tools,
    tool_api,
    reply_api,
    write_tickets,
    exported_logs,
    monkeypatch,
    private_query_writer,
):
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    knowledge.passages = [
        KnowledgePassage(source="refunds.md", ordinal=1, text="private policy", score=1)
    ]
    reply_api.return_value = reply_message(
        {"text": "private reply text", "cited": [(0, "private policy")]}
    )
    triage.outcomes["private ticket text"] = HIGH
    memory.write("1001", "T-0", "private memory text")
    tools.answers["get_order_status"] = {"status": "private order status"}
    tool_api.side_effect = [
        tool_turn(("get_order_status", {"order_id": "private order id"})),
        done(),
    ]
    tickets = write_tickets(
        [{"id": "T-1", "customer_id": "1001", "text": "private ticket text"}]
    )

    main(["run", str(tickets)])
    main(["resume", "T-1", "--approve", "--note", "private reviewer note"])

    bodies = " ".join(str(record.body) for record in exported_logs())
    assert "T-1" in bodies
    assert "refunds.md#1" in bodies  # the citation is safe, the text is not
    assert "reply drafted, citations=1" in bodies
    assert "attempt 1 of 3" in bodies
    assert "recalled 1 memories: T-0" in bodies  # the id is safe, the text is not
    assert "memory written" in bodies
    assert (
        "1 tool calls, 0 failed, 0 blocked, 0 refunds to approve: get_order_status"
        in bodies
    )
    leaked = [private for private in PRIVATE_TEXTS if private in bodies]
    assert leaked == []


@pytest.fixture
def fresh_client() -> Iterator[None]:
    """A client built in the test, not one cached by an earlier test or for later."""
    get_client.cache_clear()
    yield
    get_client.cache_clear()


def test_client_sends_no_trace_headers_to_anthropic(fresh_client):
    options = get_client().open_telemetry

    assert options["propagation"] is False
    assert options["traces"]["content_mode"] == "metadata_only"


def test_unknown_customer_id_is_not_exported(triage, write_tickets, exported_logs):
    tickets = write_tickets([{"id": "T-1", "customer_id": "C-77-private", "text": "x"}])

    main(["run", str(tickets)])

    records = exported_logs()
    exported = " ".join(f"{r.body} {dict(r.attributes)}" for r in records)
    assert "customer not found" in exported
    assert "C-77-private" not in exported


def test_malformed_customer_is_not_exported(
    triage, write_tickets, exported_logs, customers_file
):
    customers_file.write_text(
        json.dumps({"1001": {"id": "1001", "email": "private@example.com"}})
    )
    tickets = write_tickets([{"id": "T-1", "customer_id": "1001", "text": "x"}])

    main(["run", str(tickets)])

    records = exported_logs()
    exported = " ".join(f"{r.body} {dict(r.attributes)}" for r in records)
    assert "continues without customer data" in exported
    assert "private@example.com" not in exported


@pytest.mark.parametrize(
    ("endpoint", "exporter"),
    [("", ConsoleLogRecordExporter), ("http://collector:4318", OTLPLogExporter)],
)
def test_logs_go_to_the_console_or_the_collector(monkeypatch, endpoint, exporter):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", endpoint)

    assert isinstance(log_exporter(Settings()), exporter)


def test_logs_use_the_same_resource_as_traces(
    instrument, tracer_provider, attach_handler, monkeypatch
):
    monkeypatch.setenv("OTEL_ENABLED", "true")

    configure_telemetry(Settings())

    assert attach_handler.call_args.args[1] is tracer_provider.resource


def test_disabled_telemetry_attaches_no_log_handler(triage, write_tickets):
    main(["run", str(write_tickets([{"id": "T-1", "text": "calm"}]))])

    handlers = logging.getLogger(APP_LOGGER).handlers
    assert OTEL_HANDLER_NAME not in [handler.get_name() for handler in handlers]


def test_run_and_resume_logs_share_ticket_id_across_two_traces(
    triage, write_tickets, exported_logs, finished_spans
):
    """``finished_spans`` sets a real tracer provider: without it no command has a
    trace id, and the records could not tell the two traces apart."""
    triage.outcomes["urgent"] = HIGH

    main(["run", str(write_tickets([{"id": "T-1", "text": "urgent"}]))])
    main(["resume", "T-1", "--approve", "--note", "ok"])

    records = [r for r in exported_logs() if r.attributes.get("ticket_id") == "T-1"]
    assert len({record.trace_id for record in records}) == 2


@pytest.mark.parametrize(
    "name",
    [
        "OTEL_EXPORTER_OTLP_HEADERS",
        "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT",
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
        "OTEL_EXPORTER_OTLP_METRICS_HEADERS",
    ],
)
def test_otlp_overrides_are_removed(instrument, monkeypatch, name):
    monkeypatch.setenv("OTEL_ENABLED", "true")
    monkeypatch.setenv(name, "https://elsewhere.example")

    configure_telemetry(Settings())

    assert name not in os.environ


def test_failed_setup_raises_a_clear_error(instrument, monkeypatch, mocker):
    monkeypatch.setenv("OTEL_ENABLED", "true")
    mocker.patch("opentelemetry.trace.get_tracer_provider", return_value=object())

    with pytest.raises(TelemetrySetupError, match="could not start"):
        configure_telemetry(Settings())


def test_failed_setup_ends_the_command_with_exit_code_2(
    instrument, monkeypatch, mocker, caplog
):
    monkeypatch.setenv("OTEL_ENABLED", "true")
    mocker.patch("opentelemetry.trace.get_tracer_provider", return_value=object())

    code = main(["run"])

    assert code == 2
    assert "Check the OTEL_ settings" in caplog.text


def test_only_the_safe_logger_line_is_exported(exported_logs, caplog):
    logger, safe_log = get_loggers("ticket_classifier.runner")

    with caplog.at_level(logging.INFO):
        logger.info("private line")
        safe_log.info("Ticket %s started", "T-1")

    (record,) = exported_logs()
    assert record.body == "Ticket T-1 started"
    assert "export_log" not in record.attributes  # the marker is no attribute
    assert "private line" in caplog.text  # still logged, only not exported
    assert "Ticket T-1 started" in caplog.text


@pytest.fixture
def console():
    """What a handler on the root logger, like the app's console, receives."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    root = logging.getLogger()
    root.addHandler(handler)
    yield stream
    root.removeHandler(handler)


def test_exported_lines_hold_no_file_paths(
    triage, write_tickets, exported_logs, tmp_path
):
    triage.outcomes["urgent"] = HIGH
    tickets = write_tickets([{"id": "T-1", "text": "urgent"}])

    main(["run", str(tickets)])
    main(["resume", "T-1", "--approve", "--note", "ok"])
    main(["run", str(tmp_path / "missing.json")])

    bodies = " ".join(str(record.body) for record in exported_logs())
    assert "Ticket T-1 done" in bodies
    assert "Cannot load tickets: FileNotFoundError" in bodies
    leaked = [part for part in (str(tmp_path), ".json", "output/") if part in bodies]
    assert leaked == []


def test_failure_exports_its_type_and_keeps_detail_on_console(
    triage, write_tickets, exported_logs, console
):
    triage.outcomes["broken"] = None

    main(["run", str(write_tickets([{"id": "T-1", "text": "broken"}]))])

    bodies = " ".join(str(record.body) for record in exported_logs())
    assert "Ticket T-1 failed: TriageError" in bodies
    assert "No valid classification" not in bodies
    assert "No valid classification for ticket T-1" in console.getvalue()


@pytest.mark.parametrize(
    ("error", "detail"),
    [
        (psycopg.OperationalError("host secret-host user bob"), "secret-host"),
        (
            ToolServerUnavailableError("MCP server not available: /home/bob/server.py"),
            "/home/bob",
        ),
    ],
    ids=["database down", "mcp server missing"],
)
def test_setup_error_exports_its_type_and_keeps_detail_on_console(
    triage, write_tickets, exported_logs, console, mocker, error, detail
):
    mocker.patch("ticket_classifier.cli.tickets.open_knowledge_base", side_effect=error)

    code = main(["run", str(write_tickets([{"id": "T-1", "text": "x"}]))])

    bodies = " ".join(str(record.body) for record in exported_logs())
    assert code == 2
    assert type(error).__name__ in bodies
    assert detail not in bodies
    assert detail in console.getvalue()


def test_mcp_serve_starts_no_telemetry(instrument, monkeypatch, mocker):
    monkeypatch.setenv("OTEL_ENABLED", "true")
    mocker.patch("ticket_classifier.cli.serve.serve_mcp")  # would wait on stdin

    main(["mcp-serve"])

    instrument.assert_not_called()
