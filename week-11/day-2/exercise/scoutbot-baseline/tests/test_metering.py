"""Week 11 Day 2: metering, offline. Usage objects are the SDK's own type, built by hand."""
import time

import pytest
from anthropic.types import Usage

from scoutbot.metering import (
    CALL_EVENT,
    ATTR_COST_USD,
    ATTR_INPUT_TOKENS,
    ATTR_MODEL,
    TIERS,
    Meter,
    UnpricedModelError,
    cost_of,
    measure,
    pick_model,
    read_metering,
)
from scoutbot.tracing import build_tracer, read_spans

HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-5"


def _usage(inp=0, out=0, write=None, read=None):
    return Usage(input_tokens=inp, output_tokens=out,
                 cache_creation_input_tokens=write, cache_read_input_tokens=read)


# --- cost_of ---------------------------------------------------------------

def test_cost_of_prices_input_and_output():
    # Haiku 5.5 up to 100k prompt tokens: 0.10 in, 0.50 out per million
    assert cost_of(_usage(100_000, 100_000), HAIKU) == pytest.approx(0.01 + 0.05)
    # Sonnet 5.5: 2 in, 10 out per million
    assert cost_of(_usage(1000, 100), SONNET) == pytest.approx(0.002 + 0.001)


def test_cost_of_treats_missing_cache_counters_as_zero():
    assert cost_of(_usage(1000, 0, write=None, read=None), HAIKU) == pytest.approx(0.0001)


def test_cost_of_prices_cache_reads_and_writes():
    # Sonnet 5.5: cache read 0.10, cache write 2.50 per million
    assert cost_of(_usage(0, 0, read=1_000_000), SONNET) == pytest.approx(0.10)
    assert cost_of(_usage(0, 0, write=1_000_000), SONNET) == pytest.approx(2.50)


def test_cost_of_uses_the_long_prompt_price_above_100k_tokens():
    # cache reads count toward the prompt length: 90k + 20k > 100k, so all tokens at the long price
    cost = cost_of(_usage(90_000, 100, read=20_000), HAIKU)
    assert cost == pytest.approx((90_000 * 0.50 + 100 * 2.50 + 20_000 * 0.05) / 1e6)


def test_cost_of_raises_on_an_unpriced_model_never_zero():
    with pytest.raises(UnpricedModelError, match="gpt-x"):
        cost_of(_usage(10, 10), "gpt-x")


# --- pick_model ------------------------------------------------------------

def test_pick_model_hard_gets_the_strong_tier():
    assert pick_model("hard") == TIERS["strong"] == SONNET


@pytest.mark.parametrize("difficulty", ["easy", "", "unknown"])
def test_pick_model_anything_else_gets_the_cheap_tier(difficulty):
    assert pick_model(difficulty) == TIERS["cheap"] == HAIKU


# --- Meter -----------------------------------------------------------------

def test_meter_totals_add_up_over_calls():
    meter = Meter()
    meter.record("plan", HAIKU, _usage(1000, 100), 10.0)
    meter.record("draft", SONNET, _usage(2000, 200, read=500), 30.0)
    assert len(meter.calls) == 2
    assert meter.total_tokens == 1100 + 2700
    assert meter.total_cost == pytest.approx(cost_of(_usage(1000, 100), HAIKU)
                                             + cost_of(_usage(2000, 200, read=500), SONNET))
    assert meter.total_latency_ms == 40.0
    report = meter.report()
    assert "plan" in report and "draft" in report and "2 calls" in report


def test_meter_keeps_nothing_for_an_unpriced_model():
    meter = Meter()
    with pytest.raises(UnpricedModelError):
        meter.record("plan", "gpt-x", _usage(1, 1), 1.0)
    assert meter.calls == []


def test_meter_appends_one_json_line_per_call(tmp_path):
    path = tmp_path / "metering.jsonl"
    meter = Meter(path=path, run_id="T-1")
    meter.record("plan", HAIKU, _usage(1000, 100), 12.5)
    meter.record("draft", HAIKU, _usage(10, 1), 1.0)
    rows = read_metering(path)
    assert [r["label"] for r in rows] == ["plan", "draft"]
    assert rows[0]["run_id"] == "T-1"
    assert rows[0]["cost"] == pytest.approx(meter.calls[0].cost)


def test_meter_without_a_path_writes_no_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Meter().record("plan", HAIKU, _usage(1, 1), 1.0)
    assert list(tmp_path.iterdir()) == []


def test_read_metering_of_a_missing_file_is_empty(tmp_path):
    assert read_metering(tmp_path / "nothing.jsonl") == []


def test_meter_adds_each_call_as_an_event_on_the_open_span(tmp_path):
    path = tmp_path / "spans.jsonl"
    tracer = build_tracer(to_console=False, span_path=path)
    with tracer.start_as_current_span("node.planner"):
        Meter().record("plan", HAIKU, _usage(1000, 100), 5.0)
    (span,) = read_spans(path)
    (event,) = span["events"]
    assert event["name"] == CALL_EVENT
    assert event[ATTR_MODEL] == HAIKU
    assert event[ATTR_INPUT_TOKENS] == 1000
    assert event[ATTR_COST_USD] == pytest.approx(cost_of(_usage(1000, 100), HAIKU))


def test_meter_without_an_open_span_still_records():
    meter = Meter()
    meter.record("plan", HAIKU, _usage(1, 1), 1.0)
    assert len(meter.calls) == 1


# --- measure ---------------------------------------------------------------

def test_measure_times_its_block():
    with measure() as sw:
        time.sleep(0.02)
    assert 15 <= sw.ms < 1000


def test_measure_sets_the_time_even_if_the_block_raises():
    with pytest.raises(ValueError):
        with measure() as sw:
            raise ValueError("boom")
    assert sw.ms > 0
