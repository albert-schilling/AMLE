"""Our log lines to Loki: only those marked safe, with the current ticket's ids."""

import logging
from contextvars import ContextVar

from opentelemetry.instrumentation.logging.handler import LoggingHandler
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor, LogRecordExporter
from opentelemetry.sdk.resources import Resource

# Only our own loggers go to Loki: not the SDK's export logs (no feedback loop), not
# TraceVerde's or the Anthropic SDK's.
APP_LOGGER = "ticket_classifier"
OTEL_HANDLER_NAME = "ticket_classifier.otel"
# Marks a log line as safe for Loki: only ids, counts and labels, never file paths or
# ticket, customer, reviewer or error text. Use it through ``get_loggers``; unmarked
# lines stay on the console.
EXPORT_LOG = {"export_log": True}

# ticket_id and thread_id of the ticket being worked on, for its log records.
TICKET_LOG_FIELDS: ContextVar[dict[str, str]] = ContextVar("ticket_log_fields")


def get_loggers(
    name: str,
) -> tuple[logging.Logger, logging.LoggerAdapter[logging.Logger]]:
    """Two loggers for a module: console only, and console plus Loki.

    Use the second only for ids, counts and labels.
    """
    logger = logging.getLogger(name)
    return logger, logging.LoggerAdapter(logger, EXPORT_LOG)


def attach_log_handler(
    exporter: LogRecordExporter, resource: Resource
) -> LoggerProvider:
    """Send our log records to ``exporter``, with the current span's trace and span id.

    Returns the provider (to flush it). Safe to call again: an earlier handler is
    replaced.
    """
    provider = LoggerProvider(resource=resource)  # flushes at exit
    provider.add_log_record_processor(BatchLogRecordProcessor(exporter))

    app_logger = logging.getLogger(APP_LOGGER)
    for old_handler in app_logger.handlers[:]:
        if old_handler.get_name() == OTEL_HANDLER_NAME:
            app_logger.removeHandler(old_handler)
    handler = LoggingHandler(level=logging.INFO, logger_provider=provider)
    handler.set_name(OTEL_HANDLER_NAME)
    handler.addFilter(export_marked_only)
    handler.addFilter(add_ticket_fields)
    app_logger.addHandler(handler)
    return provider


def export_marked_only(record: logging.LogRecord) -> bool:
    """Log filter: export only lines marked ``EXPORT_LOG``, without the marker."""
    return bool(vars(record).pop("export_log", False))


def add_ticket_fields(record: logging.LogRecord) -> bool:
    """Log filter: add the current ticket's ids; they become log attributes."""
    vars(record).update(TICKET_LOG_FIELDS.get({}))
    return True
