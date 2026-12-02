"""Our Anthropic clients: one place for the API key and the telemetry settings.

The SDK client serves the tool calls and the reply. The structured-output calls
(triage, strategy, query) run through Pydantic AI agents on ``anthropic_model``.
Pydantic AI's own spans stay off (its default): they would carry the prompt text.
"""

from functools import cache

import pydantic_ai
from anthropic import Anthropic, APIError, AsyncAnthropic, OpenTelemetryOptions
from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.models import Model
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from ..config import get_settings

# The CLI owns its console: no first-run banner from Pydantic AI.
pydantic_ai.BANNER_ENABLED = False

API_ERRORS = (APIError, ModelAPIError)
"""An API error from the SDK or from Pydantic AI: the ticket fails, the next run
retries it."""

# No trace headers to Anthropic, and no prompt or answer text on spans.
TELEMETRY: OpenTelemetryOptions = {
    "propagation": False,
    "traces": {"content_mode": "metadata_only"},
}


@cache
def get_client() -> Anthropic:
    """Raises ``RuntimeError`` if ``ANTHROPIC_API_KEY`` is not set."""

    return Anthropic(api_key=api_key(), open_telemetry=TELEMETRY)


def anthropic_model(name: str) -> Model:
    """A Pydantic AI model on our client settings.

    Built per call, on a new async client: an async client belongs to the event loop
    it first ran on, and ``run_sync`` may run on another one. Raises
    ``RuntimeError`` if ``ANTHROPIC_API_KEY`` is not set.
    """

    client = AsyncAnthropic(api_key=api_key(), open_telemetry=TELEMETRY)

    return AnthropicModel(name, provider=AnthropicProvider(anthropic_client=client))


def api_key() -> str:
    key = get_settings().anthropic_api_key
    if key is None:
        raise RuntimeError("ANTHROPIC_API_KEY is not set")

    return key.get_secret_value()
