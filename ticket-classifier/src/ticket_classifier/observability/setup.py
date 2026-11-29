"""OpenTelemetry setup: hand the settings to the SDK, start TraceVerde, attach logs.

TraceVerde (genai_otel) instruments the Anthropic client and the LangGraph run and
node methods, for traces and metrics. The client must be created after
``configure_telemetry``; ``get_client()`` is lazy, so it is. TraceVerde sends no
logs, so ``attach_log_handler`` does.
"""

import os
from importlib.metadata import version

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.sdk._logs.export import ConsoleLogRecordExporter, LogRecordExporter
from opentelemetry.sdk.trace import TracerProvider

from ..config import Settings
from .logs import attach_log_handler

# Fixed for privacy, whatever the environment says: no prompt or answer text in the
# spans, no data to any endpoint other than our collector, no model downloads, no
# usage report to the TraceVerde maintainers.
PRIVACY_ENVIRONMENT = {
    "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "NO_CONTENT",
    "GENAI_ENABLE_CONTENT_CAPTURE": "false",
    "GENAI_OTEL_MEDIA_CAPTURE_MODE": "off",
    "GENAI_CAPTURE_RESPONSE_HEADERS": "",
    "GENAI_ROUTER_RESPONSE_HEADERS": "",
    "GENAI_ALLOW_EXTERNAL_EGRESS": "false",
    "GENAI_AIR_GAPPED": "true",
    "TRACEVERDE_TELEMETRY": "false",
}

# These would send telemetry past OTEL_EXPORTER_OTLP_ENDPOINT or add credentials.
OTLP_OVERRIDES = (
    "OTEL_EXPORTER_OTLP_HEADERS",
    *(
        f"OTEL_EXPORTER_OTLP_{signal}_{option}"
        for signal in ("TRACES", "METRICS", "LOGS")
        for option in ("ENDPOINT", "HEADERS", "PROTOCOL")
    ),
)

# Only what this app uses: no GPU polling, no database or HTTP client spans.
SCOPE_ENVIRONMENT = {
    "GENAI_ENABLED_INSTRUMENTORS": "anthropic,langgraph",
    "GENAI_ENABLE_GPU_METRICS": "false",
    "GENAI_ENABLE_MCP_INSTRUMENTATION": "false",
    # TraceVerde turns exemplars off by default; they link metrics to traces.
    "OTEL_METRICS_EXEMPLAR_FILTER": "trace_based",
}


class TelemetrySetupError(RuntimeError):
    """Telemetry is on, but TraceVerde could not set it up."""


def telemetry_environment(settings: Settings) -> dict[str, str]:
    """The env vars the OTel SDK and TraceVerde read, built from the settings."""
    resource_attributes = ",".join(
        part
        for part in (
            settings.otel_resource_attributes,
            f"service.version={version('ticket-classifier')}",
        )
        if part
    )
    return {
        "OTEL_SERVICE_NAME": settings.otel_service_name,
        "OTEL_EXPORTER_OTLP_ENDPOINT": settings.otel_exporter_otlp_endpoint,
        "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
        "OTEL_RESOURCE_ATTRIBUTES": resource_attributes,
        **SCOPE_ENVIRONMENT,
        **PRIVACY_ENVIRONMENT,
    }


def configure_telemetry(settings: Settings) -> None:
    """Start traces, metrics and logs if ``otel_enabled``; otherwise do nothing.

    The SDK reads only ``os.environ``, not ``.env``, so the settings are written
    there first. Raises ``TelemetrySetupError`` if TraceVerde could not start.
    """
    if not settings.otel_enabled:
        return
    for name in OTLP_OVERRIDES:
        os.environ.pop(name, None)
    os.environ.update(telemetry_environment(settings))

    import genai_otel  # only when enabled: it sets up global OTel providers

    genai_otel.instrument()  # type: ignore[no-untyped-call]  # TraceVerde has no hints
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):  # it logs setup errors, no raise
        raise TelemetrySetupError("TraceVerde could not start, see the log above")
    # The same resource as the traces, so logs and spans name the same service.
    attach_log_handler(log_exporter(settings), provider.resource)


def log_exporter(settings: Settings) -> LogRecordExporter:
    """OTLP to the collector, or the console if the endpoint is empty."""
    if settings.otel_exporter_otlp_endpoint == "":
        return ConsoleLogRecordExporter()
    return OTLPLogExporter()  # reads OTEL_EXPORTER_OTLP_ENDPOINT, adds /v1/logs
