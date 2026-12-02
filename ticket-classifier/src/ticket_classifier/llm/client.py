"""Anthropic API client."""

from functools import cache

from anthropic import Anthropic, AsyncAnthropic, OpenTelemetryOptions

from ..config import get_settings

# No trace headers to Anthropic, and no prompt or answer text on spans.
TELEMETRY: OpenTelemetryOptions = {
    "propagation": False,
    "traces": {"content_mode": "metadata_only"},
}


@cache
def get_client() -> Anthropic:
    """Raises ``RuntimeError`` if ``ANTHROPIC_API_KEY`` is not set."""
    return Anthropic(api_key=api_key(), open_telemetry=TELEMETRY)


def new_async_client() -> AsyncAnthropic:
    """The async twin of ``get_client``, for Pydantic AI. New per call, not cached:
    an async client belongs to the event loop it first ran on.

    Raises ``RuntimeError`` if ``ANTHROPIC_API_KEY`` is not set."""
    return AsyncAnthropic(api_key=api_key(), open_telemetry=TELEMETRY)


def api_key() -> str:
    key = get_settings().anthropic_api_key
    if key is None:
        raise RuntimeError("ANTHROPIC_API_KEY is not set")
    return key.get_secret_value()
