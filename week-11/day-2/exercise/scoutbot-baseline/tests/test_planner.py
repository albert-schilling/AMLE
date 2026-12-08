"""Week 11 Day 2: the planner, offline. The SDK boundary `scoutbot.planner._client` is patched."""
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from anthropic.types import Usage

from scoutbot.metering import TIERS, Meter
from scoutbot.orchestrator import initial_state
from scoutbot.planner import (
    PLAN_SCHEMA,
    _parse_plan,
    assess_difficulty,
    build_planning_team,
    plan_ticket,
    planner_node,
)
from scoutbot.tracing import build_tracer, read_spans, run_span


def _response(steps=None, *, text=None):
    """A reply as structured output returns it: a thinking block, then one text block with the JSON."""
    body = text if text is not None else json.dumps({"steps": steps})
    blocks = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=body)]
    return SimpleNamespace(content=blocks, usage=Usage(input_tokens=500, output_tokens=40))


class StubKB:
    def search(self, query, *, k=3):
        return [SimpleNamespace(source="refunds", text="Refunds take five business days.")]


def _get_customer(cid):
    return {"found": True, "customer_id": cid, "plan": "pro", "past_refunds_90d": 0}


def _get_order(order_id):
    return {"found": True, "order_id": order_id.upper(), "status": "in_transit"}


# --- _parse_plan -----------------------------------------------------------

def test_parse_plan_keeps_the_order():
    assert _parse_plan(_response(["research", "refund"])) == ["research", "refund"]


def test_parse_plan_drops_unknown_names_and_repeats():
    assert _parse_plan(_response(["billing", "order", "order", "refund"])) == ["order", "refund"]


@pytest.mark.parametrize("steps", [[], None, ["billing"], "research"])
def test_parse_plan_falls_back_to_research(steps):
    assert _parse_plan(_response(steps)) == ["research"]


@pytest.mark.parametrize("text", ["", "not json", "[1, 2]", '{"plan": ["order"]}'])
def test_parse_plan_without_valid_json_falls_back_to_research(text):
    assert _parse_plan(_response(text=text)) == ["research"]


def test_parse_plan_without_any_text_falls_back_to_research():
    assert _parse_plan(SimpleNamespace(content=[])) == ["research"]


# --- assess_difficulty -----------------------------------------------------

@pytest.mark.parametrize("text", [
    "How long do refunds take?",
    "Where is my order ORD-1042?",
    "Can I get a refund?",
])
def test_one_intent_tickets_are_easy(text):
    assert assess_difficulty(text) == "easy"


@pytest.mark.parametrize("text", [
    "Check the refund policy, then refund me.",
    "I was charged twice and where is ORD-1042?",
    "What is the warranty? And how do I reset my password?",
    "word " * 100,
])
def test_multi_step_or_long_tickets_are_hard(text):
    assert assess_difficulty(text) == "hard"


# --- plan_ticket (patched _client) -----------------------------------------

@patch("scoutbot.planner._client")
def test_plan_ticket_returns_the_plan_from_one_structured_call(client):
    client.return_value.messages.create.return_value = _response(["research", "refund"])
    assert plan_ticket("Check the policy, then refund me.") == ["research", "refund"]
    client.return_value.messages.create.assert_called_once()
    kwargs = client.return_value.messages.create.call_args.kwargs
    assert kwargs["output_config"]["format"] == {"type": "json_schema", "schema": PLAN_SCHEMA}
    assert "tool_choice" not in kwargs  # forced tool use is a 400 on Claude 5.5 models


@patch("scoutbot.planner._client")
def test_plan_ticket_records_the_call_on_the_meter(client):
    client.return_value.messages.create.return_value = _response(["order"])
    meter = Meter()
    plan_ticket("Where is ORD-1042?", meter=meter)
    (call,) = meter.calls
    assert call.label == "plan"
    assert call.input_tokens == 500 and call.output_tokens == 40
    assert call.latency_ms >= 0


@patch("scoutbot.planner._client")
def test_plan_ticket_tiers_by_difficulty(client):
    client.return_value.messages.create.return_value = _response(["research"])
    create = client.return_value.messages.create
    plan_ticket("How long do refunds take?")
    assert create.call_args.kwargs["model"] == TIERS["cheap"]
    plan_ticket("Check the refund policy, then refund me.")
    assert create.call_args.kwargs["model"] == TIERS["strong"]


@patch("scoutbot.planner._client")
def test_plan_ticket_uses_a_given_model(client):
    client.return_value.messages.create.return_value = _response(["research"])
    plan_ticket("Check the refund policy, then refund me.", model=TIERS["cheap"])
    assert client.return_value.messages.create.call_args.kwargs["model"] == TIERS["cheap"]


# --- planner_node (stub) ---------------------------------------------------

def test_planner_node_writes_plan_and_one_transcript_step():
    out = planner_node({"ticket_text": "anything"}, make_plan=lambda text: ["order", "refund"])
    assert out == {"plan": ["order", "refund"], "transcript": ["planner->order,refund"]}


# --- the whole planning team -----------------------------------------------

def _team(**kwargs):
    return build_planning_team(get_customer=_get_customer, get_order_status=_get_order, kb=StubKB(), **kwargs)


def test_planning_team_runs_every_planned_specialist_in_order():
    team = _team(make_plan=lambda text: ["research", "refund"])
    out = team.invoke(initial_state("T-1", "Check the policy, then refund me.", "1001", 40.0))
    assert out["transcript"] == [
        "look_up_customer",
        "planner->research,refund",
        "supervisor->research",
        "supervisor->refund",
        "supervisor:done",
    ]
    assert [a["specialty"] for a in out["answers"]] == ["research", "refund"]
    assert "five business days" in out["answers"][0]["answer"]
    assert "EUR 40.00" in out["answers"][1]["answer"]


@patch("scoutbot.planner._client")
def test_planning_team_meters_the_plan_and_puts_it_on_the_trace(client, tmp_path):
    client.return_value.messages.create.return_value = _response(["research"])
    meter = Meter(path=tmp_path / "metering.jsonl", run_id="T-2")
    tracer = build_tracer(to_console=False, span_path=tmp_path / "spans.jsonl")
    team = _team(meter=meter, tracer=tracer)
    with run_span(tracer, "T-2"):
        out = team.invoke(initial_state("T-2", "How long do refunds take?", "1001"))
    assert out["answers"][0]["specialty"] == "research"
    assert [c.label for c in meter.calls] == ["plan"]
    planner_span = next(s for s in read_spans(tmp_path / "spans.jsonl") if s["node"] == "planner")
    assert [e["name"] for e in planner_span["events"]] == ["scoutbot.model_call"]
