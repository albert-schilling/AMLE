"""The triage call: a Pydantic AI agent driven by fake models. No key, no network:
``conftest.py`` sets ``ALLOW_MODEL_REQUESTS = False``."""

from collections.abc import Sequence
from datetime import date, timedelta

import pytest
from helpers import LOW, REFUND_PASSAGE, retrieved
from langgraph.runtime import Runtime
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models import Model
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.profiles import ModelProfile
from pytest_mock import MockerFixture

from ticket_classifier.config import get_settings
from ticket_classifier.llm import TriageError, classify_ticket
from ticket_classifier.llm import triage as triage_module
from ticket_classifier.models import (
    Ticket,
    TicketClassification,
    ToolCall,
    ToolUse,
    initial_state,
)
from ticket_classifier.nodes import node_triage
from ticket_classifier.nodes.names import TRIAGE
from ticket_classifier.policy import apply_triage_rules
from ticket_classifier.workflow.graph import build_workflow

TICKET = Ticket(id="T-1", text="My card was charged twice")
TODAY = date.today()


def native_test_model(**kwargs: str) -> TestModel:
    """A ``TestModel`` that, like Claude, supports native structured output."""
    return TestModel(profile=ModelProfile(supports_json_schema_output=True), **kwargs)


def classify(
    model: Model, mocker: MockerFixture, tool_calls: Sequence[ToolCall] = ()
) -> TicketClassification:
    """The triage call with ``model`` in place of the real one."""
    mocker.patch.object(triage_module, "triage_model", lambda: model)
    return classify_ticket(TICKET, None, [], tool_calls)


def answers(*texts: str) -> tuple[FunctionModel, list[int]]:
    """A model that answers with these texts in turn; records how often it ran."""
    calls: list[int] = []

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        calls.append(1)
        return ModelResponse(parts=[TextPart(texts[len(calls) - 1])])

    return FunctionModel(respond), calls


def classification(**fields: str | bool) -> str:
    base = {"category": "billing", "priority": "low", "asks_for_refund": False}
    return TicketClassification(**{**base, **fields}).model_dump_json()


def order(status: str, estimated: date) -> ToolCall:
    return ToolCall(
        name="get_order_status",
        arguments={"order_id": "ORD-1"},
        result={"status": status, "estimated_delivery": estimated.isoformat()},
    )


# The agent


def test_the_agent_has_no_model_until_it_runs():
    assert triage_module.triage_agent.model is None


def test_test_model_returns_exactly_the_output_asked_for(mocker):
    # Native output is text: TestModel needs custom_output_text, a bare one fails.
    model = native_test_model(
        custom_output_text=classification(category="technical", priority="high")
    )

    result = classify(model, mocker)

    assert result == TicketClassification(
        category="technical", priority="high", asks_for_refund=False
    )


def test_invalid_output_is_retried_once(mocker):
    model, calls = answers(
        '{"category": "billing", "priority": "urgent!!"}', classification()
    )

    assert classify(model, mocker) == LOW
    assert len(calls) == 2


def test_output_still_invalid_after_the_retry_raises(mocker):
    model, calls = answers("no json", "still no json")

    with pytest.raises(TriageError, match="No valid classification for ticket T-1"):
        classify(model, mocker)
    assert len(calls) == 2


def test_a_real_model_request_is_blocked_in_tests(mocker, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    get_settings.cache_clear()

    with pytest.raises(RuntimeError, match="ALLOW_MODEL_REQUESTS"):
        classify_ticket(TICKET, None, [])


def test_the_real_model_comes_from_the_settings(monkeypatch):
    monkeypatch.setenv("MODEL", "claude-test")
    get_settings.cache_clear()

    model = triage_module.triage_model()

    assert isinstance(model, AnthropicModel)
    assert model.model_name == "claude-test"


# The rules, fixed in code: no second call


def test_money_back_is_billing_without_a_retry(mocker):
    model, calls = answers(classification(category="technical", asks_for_refund=True))

    result = classify(model, mocker)

    assert (result.category, result.asks_for_refund) == ("billing", True)
    assert len(calls) == 1


def test_a_late_order_is_at_least_medium_without_a_retry(mocker):
    model, calls = answers(classification(priority="low"))
    late = order("in_transit", TODAY - timedelta(days=3))

    assert classify(model, mocker, [late]).priority == "medium"
    assert len(calls) == 1


@pytest.mark.parametrize(
    "call",
    [
        order("in_transit", TODAY + timedelta(days=3)),  # not due yet
        order("delivered", TODAY - timedelta(days=3)),  # arrived
        ToolCall(name="get_order_status", arguments={}, error="timed out"),
    ],
)
def test_no_late_order_keeps_low(call):
    fixed = apply_triage_rules(LOW, [call], TODAY)

    assert fixed.classification == LOW
    assert fixed.rules_applied == ()


def test_high_stays_high_with_a_late_order():
    high = TicketClassification(
        category="billing", priority="high", asks_for_refund=False
    )
    late = order("processing", TODAY - timedelta(days=1))

    assert apply_triage_rules(high, [late], TODAY).classification == high


# The node


def test_the_node_sends_the_prompt_and_returns_the_classification(triage, make_ticket):
    update = node_triage(
        {
            "ticket": make_ticket(text="My card was charged twice"),
            "customer": None,
            "tool_use": ToolUse(),
            "retrieval": retrieved(REFUND_PASSAGE),
        },
        Runtime(),
    )

    assert update == {"classification": LOW}
    assert "My card was charged twice" in triage.last_prompt
    assert REFUND_PASSAGE.text in triage.last_prompt
    assert f"Today: {TODAY.isoformat()}." in triage.last_prompt


def test_custom_event_arrives_before_the_node_update(
    triage, mocker, make_ticket, workflow_context
):
    chunks = list(
        build_workflow().stream(
            initial_state(make_ticket(id="T-1")),
            context=workflow_context,
            stream_mode=["updates", "custom"],
        )
    )

    custom = chunks.index(
        ("custom", {"event": "calling model", "ticket_id": "T-1", "model": mocker.ANY})
    )
    triage_update = next(
        i
        for i, (mode, data) in enumerate(chunks)
        if mode == "updates" and TRIAGE in data
    )
    assert custom < triage_update
