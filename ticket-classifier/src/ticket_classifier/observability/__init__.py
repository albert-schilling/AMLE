"""What the app tells about itself: console logs, the local event log, OpenTelemetry.

- ``logging_config``: console and ``LOG_FILE``, with all text.
- ``event_log``: every workflow event to ``EVENT_LOG_FILE``, local only.
- ``setup``, ``logs``, ``spans``: OpenTelemetry. Only safe log lines and span
  attributes (ids, labels, counts, scores, citations) leave the process.

The rest of the app imports from here; only tests import the submodules directly.
"""

from .event_log import log_event
from .logging_config import configure_logging
from .logs import get_loggers
from .setup import TelemetrySetupError, configure_telemetry
from .spans import (
    record_failure,
    record_pause,
    record_reused,
    record_state,
    record_status,
    ticket_span,
)

__all__ = [
    "TelemetrySetupError",
    "configure_logging",
    "configure_telemetry",
    "get_loggers",
    "log_event",
    "record_failure",
    "record_pause",
    "record_reused",
    "record_state",
    "record_status",
    "ticket_span",
]
