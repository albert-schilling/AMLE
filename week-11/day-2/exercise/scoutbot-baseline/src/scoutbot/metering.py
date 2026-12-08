"""Week 11 Day 2: what a model call costs and how long it takes.

Every Anthropic reply carries `response.usage`: `input_tokens`, `output_tokens` and two cache
counters (`cache_creation_input_tokens`, `cache_read_input_tokens`, either may be `None`). Cost is
tokens times price, so this module needs no new dependency:

- `PRICING` and `cost_of` turn a `usage` into dollars;
- `Meter` collects one `CallRecord` per call and reports the run total. Each call is also
  appended to a JSONL file (if the `Meter` has a `path`) and added as an event to the current
  trace span (a no-op when no span is open);
- `measure()` times a block with `perf_counter`;
- `TIERS` and `pick_model` choose the cheap or the strong model.

Thread one `Meter` through a run. A new `Meter` per call resets the totals.
"""
from __future__ import annotations

import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional, Protocol

from opentelemetry import trace

Difficulty = Literal["easy", "hard"]


class Usage(Protocol):
    """The fields of `anthropic.types.Usage` this module reads."""

    input_tokens: int
    output_tokens: int
    cache_creation_input_tokens: Optional[int]
    cache_read_input_tokens: Optional[int]


@dataclass(frozen=True)
class Price:
    """USD per million tokens. `cache_write` is the 5-minute cache write, the default TTL."""

    input: float
    output: float
    cache_write: float
    cache_read: float


@dataclass(frozen=True)
class ModelPricing:
    """A model's price, with an optional higher price for long prompts.

    A prompt counts all input tokens, cache reads and writes included. Above `long_prompt_tokens` the
    whole request is priced at `long`.
    """

    base: Price
    long: Optional[Price] = None
    long_prompt_tokens: int = 0


# Prices checked on 2026-12-08 at https://platform.claude.com/docs/en/about-claude/pricing.
# They change: check again before trusting a report.
PRICING: dict[str, ModelPricing] = {
    "claude-haiku-5-5": ModelPricing(
        base=Price(input=0.10, output=0.50, cache_write=0.125, cache_read=0.01),
        long=Price(input=0.50, output=2.50, cache_write=0.625, cache_read=0.05),
        long_prompt_tokens=100_000,
    ),
    "claude-sonnet-5-5": ModelPricing(
        base=Price(input=2.00, output=10.00, cache_write=2.50, cache_read=0.10),
    ),
    # Still the default `core.MODEL`, so it keeps a price.
    "claude-haiku-4-5": ModelPricing(
        base=Price(input=1.00, output=5.00, cache_write=1.25, cache_read=0.10),
    ),
}

PER_MILLION = 1_000_000

DEFAULT_METERING_PATH = Path(__file__).resolve().parents[2] / "scoutbot_metering.jsonl"

# The span event for one model call. Token and model keys follow the OpenTelemetry GenAI
# conventions; cost, latency and label are our own.
CALL_EVENT = "scoutbot.model_call"
ATTR_LABEL = "scoutbot.call.label"
ATTR_MODEL = "gen_ai.request.model"
ATTR_INPUT_TOKENS = "gen_ai.usage.input_tokens"
ATTR_OUTPUT_TOKENS = "gen_ai.usage.output_tokens"
ATTR_CACHE_WRITE_TOKENS = "gen_ai.usage.cache_creation.input_tokens"
ATTR_CACHE_READ_TOKENS = "gen_ai.usage.cache_read.input_tokens"
ATTR_COST_USD = "scoutbot.call.cost_usd"
ATTR_LATENCY_MS = "scoutbot.call.latency_ms"


class UnpricedModelError(KeyError):
    """A model with no entry in `PRICING`. Raised so a report never shows a wrong $0.00."""


def _price_for(model: str, prompt_tokens: int) -> Price:
    pricing = PRICING.get(model)
    if pricing is None:
        raise UnpricedModelError(f"no price for model {model!r}; add it to PRICING")
    if pricing.long is not None and prompt_tokens > pricing.long_prompt_tokens:
        return pricing.long
    return pricing.base


def cost_of(usage: Usage, model: str) -> float:
    """The cost of one call in USD. Raises `UnpricedModelError` for a model not in `PRICING`."""
    cache_write = usage.cache_creation_input_tokens or 0
    cache_read = usage.cache_read_input_tokens or 0
    prompt_tokens = usage.input_tokens + cache_write + cache_read
    price = _price_for(model, prompt_tokens)
    dollars = (
        usage.input_tokens * price.input
        + usage.output_tokens * price.output
        + cache_write * price.cache_write
        + cache_read * price.cache_read
    )
    return dollars / PER_MILLION


@dataclass(frozen=True)
class CallRecord:
    """One metered model call."""

    label: str
    model: str
    input_tokens: int
    output_tokens: int
    cache_write_tokens: int
    cache_read_tokens: int
    cost: float
    latency_ms: float

    @property
    def tokens(self) -> int:
        return self.input_tokens + self.output_tokens + self.cache_write_tokens + self.cache_read_tokens


@dataclass
class Meter:
    """Collects one `CallRecord` per model call in a run.

    `path`: also append each call as one JSON line to this file (none if `None`).
    `run_id`: written into each line, so calls of one run can be found again.
    """

    path: Optional[Path] = None
    run_id: Optional[str] = None
    calls: list[CallRecord] = field(default_factory=list)

    def record(self, label: str, model: str, usage: Usage, latency_ms: float) -> CallRecord:
        """Price the call, keep it, save it and add it to the current span.

        Raises for an unpriced model, before anything is kept or saved.
        """
        call = CallRecord(
            label=label,
            model=model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_write_tokens=usage.cache_creation_input_tokens or 0,
            cache_read_tokens=usage.cache_read_input_tokens or 0,
            cost=cost_of(usage, model),
            latency_ms=latency_ms,
        )
        self.calls.append(call)
        if self.path is not None:
            self._append(Path(self.path), call)
        _add_span_event(call)
        return call

    def _append(self, path: Path, call: CallRecord) -> None:
        line = {
            "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "run_id": self.run_id,
            **asdict(call),
        }
        with open(path, "a") as f:
            f.write(json.dumps(line) + "\n")

    @property
    def total_cost(self) -> float:
        return sum(c.cost for c in self.calls)

    @property
    def total_tokens(self) -> int:
        return sum(c.tokens for c in self.calls)

    @property
    def total_latency_ms(self) -> float:
        return sum(c.latency_ms for c in self.calls)

    def report(self) -> str:
        """One line per call and a total line."""
        header = f"{'label':<10} {'model':<18} {'in':>7} {'out':>6} {'cache':>7} {'ms':>8} {'USD':>10}"
        lines = [header, "-" * len(header)]
        for c in self.calls:
            cache = c.cache_write_tokens + c.cache_read_tokens
            lines.append(
                f"{c.label:<10} {c.model:<18} {c.input_tokens:>7} {c.output_tokens:>6} {cache:>7} "
                f"{c.latency_ms:>8.0f} {c.cost:>10.6f}"
            )
        lines.append("-" * len(header))
        lines.append(
            f"{'total':<10} {f'{len(self.calls)} calls':<18} {'':>7} {'':>6} {'':>7} "
            f"{self.total_latency_ms:>8.0f} {self.total_cost:>10.6f}  ({self.total_tokens} tokens)"
        )
        return "\n".join(lines)


def _add_span_event(call: CallRecord) -> None:
    """Add the call to the span that is open now, e.g. the `node.planner` span.

    An event, not attributes: one node can make several calls, and attributes would overwrite each
    other. Without an open span, `get_current_span()` returns a non-recording span and this does nothing.
    """
    trace.get_current_span().add_event(
        CALL_EVENT,
        {
            ATTR_LABEL: call.label,
            ATTR_MODEL: call.model,
            ATTR_INPUT_TOKENS: call.input_tokens,
            ATTR_OUTPUT_TOKENS: call.output_tokens,
            ATTR_CACHE_WRITE_TOKENS: call.cache_write_tokens,
            ATTR_CACHE_READ_TOKENS: call.cache_read_tokens,
            ATTR_COST_USD: call.cost,
            ATTR_LATENCY_MS: round(call.latency_ms, 2),
        },
    )


def read_metering(path: Optional[Path] = None) -> list[dict]:
    """Every saved call, oldest first. `[]` if the file does not exist yet."""
    path = Path(path) if path else DEFAULT_METERING_PATH
    if not path.exists():
        return []
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


@dataclass
class Stopwatch:
    """The wall time of a `measure()` block, set when the block ends."""

    ms: float = 0.0


@contextmanager
def measure() -> Iterator[Stopwatch]:
    """Time a block: `with measure() as sw: resp = ...`, then read `sw.ms`.

    `sw.ms` is set even if the block raises, so a failed call can still be timed.
    """
    sw = Stopwatch()
    start = time.perf_counter()
    try:
        yield sw
    finally:
        sw.ms = (time.perf_counter() - start) * 1000


TIERS: dict[str, str] = {
    "cheap": "claude-haiku-5-5",
    "strong": "claude-sonnet-5-5",
}


def pick_model(difficulty: str) -> str:
    """`hard` gets the strong model; anything else the cheap one, the safe default."""
    return TIERS["strong"] if difficulty == "hard" else TIERS["cheap"]
