# W11 D2 - Planner and metering plan

The exercise adds a model-backed planner in front of Day 1's supervisor, and a thin
cost/latency meter. Source: `exercises.md` next to this file. Work happens in
`scoutbot-baseline/`, on a branch.

## Where we start

- `orchestrator.py` has the team: `look_up_customer`, three worker subgraphs,
  `supervisor_node` looping over `plan`, `build_supervisor`. The `plan` is typed in by
  hand; `classify_specialty` is a keyword rule that sends "how long do refunds take?"
  to `refund`.
- `core.py` calls the Anthropic SDK through `_client()` with one `MODEL` constant.
- Nothing reads `response.usage`; only `loop.py` times turns with `perf_counter`.
- Our long-term app (`ticket-classifier`) has no team yet (W11 D1 not ported), no
  cost tracking, per-call model settings in `config.py`, and runs structured output
  through Pydantic AI. TraceVerde spans already carry tokens per call when OTel is on.

## Part 0: Baseline gaps (done)

| Gap | Effect | Fix |
| --- | --- | --- |
| Every worker writes `answer` (last write wins) | A plan `["research", "refund"]` returns only the refund answer; the policy answer is lost | Collect one answer per step (e.g. `answers: Annotated[list, add]` written by the supervisor, or `finalize` joins them) |
| `supervisor_node` trusts `plan` | An unknown name makes `Command(goto=...)` fail at run time | Drop names not in `SPECIALTIES` in the supervisor too, not only in the planner |
| `build_supervisor` does not take `get_customer` | Tests depend on `mock_customers.json` | Inject it, like `orchestrator_builder` does |
| The supervisor test checks only the transcript | The lost answer above is not caught | Assert the answers of a two-step plan |

Done: `answers` on `TeamState`, written by the supervisor; unknown steps dropped;
`get_customer` injected; three new tests.

## Decisions

| Topic | Choice | Why |
| --- | --- | --- |
| Models | Claude 5 family: `claude-haiku-5-5` (cheap), `claude-sonnet-5-5` (strong) (decided) | Current models |
| Prices | Confirm on the Anthropic pricing page, date the table | Prices drift |
| Where | In the baseline only, not ported to `ticket-classifier` (decided) | |
| Python | `.python-version` 3.14.10, as in `ticket-classifier`; plain `uv run pytest` works | The default 3.15 has no onnxruntime wheel |
| Planner output | Structured output (`output_config.format`), not a forced `make_plan` tool | Forced tool use is a 400 on Claude 5.5 models |
| One `Meter` per run | Passed into `build_planning_team`, threaded to `plan_ticket` | Totals must not reset per call |
| Demos | `run_cost.py` (no key) built; `run_planner.py` needs a key: **costs money, ask first** | |

## Part 1: Metering (`src/scoutbot/metering.py`)

1. [x] `PRICING`: input, output, cache write, cache read per million tokens for both
   models, with a dated comment.
2. [x] `cost_of(usage, model)`: cache counters `None` → 0; unknown model raises.
3. [x] `CallRecord`, `Meter.record()`, `total_cost`, `total_tokens`, `report()`.
4. [x] `measure()` context manager, `sw.ms`.
5. [x] `TIERS`, `pick_model(difficulty)`: only `hard` gets the strong model.

Done. Haiku 5.5 has a higher price for prompts over 100k tokens (all input,
cache included); `cost_of` uses it. Cache writes are priced at the 5-minute rate.
`claude-haiku-4-5` keeps a price: it is still `core.MODEL`.

Added (asked): each call is kept beyond the run.

- **File:** `Meter(path=..., run_id=...)` appends one JSON line per call
  (default `scoutbot_metering.jsonl`, git-ignored); `read_metering()` reads it back.
  No `path`, no file (tests).
- **Trace:** each call is a `scoutbot.model_call` event on the open span (GenAI
  token keys, plus cost and latency); no span, no-op. The JSONL span exporter now
  writes span events, so they land in `scoutbot_spans.jsonl` too.
- Tests for both in Part 3; `run_planner.py` writes both files.

## Part 2: Planner (`src/scoutbot/planner.py`)

6. [x] `MAKE_PLAN_TOOL` (`steps`: ordered array, enum of `SPECIALTIES`) and the system
   prompt (three specialists, most tickets need one, policy questions are `research`).
7. [x] `_parse_plan` (keep order, drop unknowns, empty → `["research"]`) and
   `plan_ticket(ticket_text, *, model=None, meter=None)` through `_client()` with
   `tool_choice` forced, timed with `measure()`, recorded as `"plan"`.
8. [x] `assess_difficulty`: no model call; `hard` for several intents, sequence words
   ("then", "and also"), or long text.
9. [x] `planner_node(state, make_plan=plan_ticket)`: writes `plan` and one transcript
   step (`planner->research,refund`).
10. [x] `build_planning_team(get_customer, make_plan, get_order_status, kb, meter)`:
    `START -> look_up_customer -> planner -> supervisor <-> workers -> END`, reusing
    `build_workers`, `supervisor_node`, `look_up_customer_node`.

Done. Notes:

- `_parse_plan` also drops repeats and keeps at most three steps.
- `assess_difficulty` counts a refund intent only when the ticket asks for one
  ("refund me", "a refund"), so "how long do refunds take?" stays `easy`.
- `build_planning_team` takes an optional `tracer` (as `graph.py` does): the three
  team nodes get spans, and the planner's `scoutbot.model_call` event lands on
  `node.planner`.

## Part 3: Demos and tests

11. [x] `run_cost.py`: recorded `Usage` numbers, per-call report, Haiku vs Sonnet,
    projection for N tickets per day.
12. [x] `run_planner.py`: one-, two- and three-step tickets with one `Meter`.
    **Costs money: ask first.**
13. [x] `tests/test_metering.py`: `cost_of` (base, cache reads, raise), `pick_model`
    both ways, `Meter` totals, `measure()` over a short sleep.
14. [x] `tests/test_planner.py`: `_parse_plan`; `plan_ticket` with patched `_client`
    (plan, meter record, cheap vs strong model); `planner_node` with a stub; the whole
    team end to end with a stub plan `["research", "refund"]`, both workers ran and
    both answers kept.
15. [ ] Full suite green; branch and PR. **Ask first.**

Status: 288 passed, 2 skipped. `run_planner.py` ran (2026-12-08): plans `research`;
`research, refund`; `order, research, refund`. Three calls, USD 0.0027, about 1.5 s each.

**Change from the exercise:** Claude Haiku 5.5 and Sonnet 5.5 reject a forced
`tool_choice` (400). The forced tool only existed to get JSON back, so the planner uses
structured output instead: `output_config.format` with the same schema (guaranteed
JSON), effort `low` (thinking tokens count toward `max_tokens` and are paid as output).

## Expected outcome

- [x] `cost_of` reads `usage` and raises on an unpriced model (`UnpricedModelError`)
- [x] `Meter` accumulates cost and latency per call and reports a total; also saved
  to a JSONL file and the trace
- [x] `pick_model` with cheap as default (Haiku 5.5; `hard` → Sonnet 5.5)
- [x] `plan_ticket` returns valid ordered specialties, falls back to `["research"]`;
  via structured output, not a forced tool (400 on Claude 5.5, see Part 3)
- [x] Planner tiers by difficulty: a one-liner on Haiku, a multi-part ticket on Sonnet
  (tested, and seen in the real run)
- [x] `build_planning_team` = supervisor with the planner in front, workers unchanged
- [x] `run_cost.py` without a key; `run_planner.py` with one (ran 2026-12-08)
- [x] Offline tests for all of the above, end to end included
- [x] Day 1 and Week 10 suite still passes: 288 passed, 2 skipped
- [ ] Branch with an open PR: left to the user

"Prove the mis-route is fixed" (if you finish early): done in the real run.
"How long do refunds take?" → `research`, for USD 0.00006 and 1.9 s on Haiku 5.5.

## Detours: exercise parts that should not stay long term

| Exercise part | Long term instead | Why |
| --- | --- | --- |
| A hand-threaded `Meter` and `measure()` | Tokens and duration on the spans (TraceVerde already records them), cost computed in the report or the collector | A second record next to the traces drifts and must be passed through every call |
| Raw `messages.create` with forced `tool_choice`, patching `_client` | A Pydantic AI agent with `output_type`, faked with `TestModel` / `FunctionModel`; usage from `result.usage()` | Our app runs all structured output through Pydantic AI |
| `assess_difficulty` keyword heuristic for per-ticket tiering | Model per call role in `config.py` (exists); tier per ticket only if an eval set shows it pays | A guess about difficulty, unmeasured (TODO #23 triage evals) |
| A separate planner call before triage | Let the existing triage output the plan, or plan from triage's result | One call less (TODO #12) |
| `run_cost.py`, `run_planner.py` | `make run` plus a cost line in the run summary | One way to run tickets |
| `classify_specialty` keyword dispatcher | Removed once the planner exists | It is the bug the day fixes |
| "If you finish early": cache estimate only | Turn on prompt caching for long, fixed system prompts | The estimate is a step, caching is the lever |

What should stay: the price table with a date and the raise on unknown models, the
`["research"]` fallback, invalid steps dropped, the planner → supervisor split, and
the end-to-end test with a stub plan.

## Open questions

None.
