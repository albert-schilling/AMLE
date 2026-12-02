# W10 D4 - Pydantic AI triage plan

Let a framework hold the triage contract: a Pydantic AI agent with
`output_type=TicketClassification` derives the schema, validates the answer and
retries on a miss. Add output validators for rules the type cannot express. Test it
offline with Pydantic AI's fake models. Source:
`week-10/day-4/exercise/exercises.md`, mapped onto this app.

## Where we start

The exercise replaces Week 7's hand-written plumbing: a tool schema written by hand,
a forced tool call, digging out the `tool_use` block, `model_validate`, and a retry in
`try/except`. **We do not have that plumbing.** `llm/triage.py` already makes one
`messages.parse(output_format=TicketClassification)` call: the SDK derives the schema,
the API's structured outputs guarantee its form, and the SDK validates it. What we
lack is a check of the *meaning*, with a retry.

So the gain today is not less plumbing but:

- **output validators:** rules the type cannot say, with a bounded re-prompt;
- **fake models for tests:** `TestModel`, `FunctionModel`, and a hard
  `ALLOW_MODEL_REQUESTS = False` backstop, instead of patching the client.

The cost is a second way to call Anthropic next to the SDK (reply, tools, queries and
strategy stay on the SDK). The plan therefore ends with a decision on whether it stays.

## Decisions

| Topic | Choice | Why |
| --- | --- | --- |
| Scope | Replace only the inside of `classify_ticket` in `llm/triage.py`; same signature, same `TicketClassification`, same `TriageError` | The node, the graph and the other calls do not change. No second triage path next to the old one |
| Dependency | `pydantic-ai-slim[anthropic]`, pinned as the exercise says (`>=2.27,<3`) | The full `pydantic-ai` pulls OpenAI, Google, logfire, a CLI and a web UI we do not use |
| Agent | Module-level `Agent(output_type=..., system_prompt=SYSTEM_PROMPT, retries=1)` with **no bound model** | Key-free import, as the exercise insists |
| Model | Built at call time from our settings: `AnthropicModel(settings.model, provider=AnthropicProvider(anthropic_client=...))` with the async twin of our configured client | One place decides the model (`Settings`), one place the API key and the client's telemetry settings (`llm/client.py`) |
| Output mode | Native structured output (`NativeOutput`) if Pydantic AI supports it for Anthropic in the pinned version; else its default tool output | Keeps the API's guarantee of the form; the retry is then only for meaning. Check the docs first |
| Validators | (1) a ticket that asks for money back is `billing`; (2) a late order (a tool result still on its way after its estimated delivery) is at least `medium`. One output validator **fixes both in code** (`policy/triage.py`), no `ModelRetry` | Both rules are in the prompt and broke in demos (T-1105, T-6001: TODO #23). Decided: a fixed rule is fixed in code, cheaper and always right; a re-prompt only for invalid output |
| Errors | `UnexpectedModelBehavior` (retries spent, refusal, `max_tokens`) → `TriageError`; Pydantic AI's HTTP errors → the same exit as `APIError` today | The runner and its tests keep one error type per cause |
| Telemetry | Pydantic AI's own instrumentation off; the SDK client's metadata-only spans stay. Check that a span shows no prompt or answer text | Privacy rule: no ticket text in spans. Pydantic AI spans include content unless told otherwise |
| Tests | `ALLOW_MODEL_REQUESTS = False` in `conftest.py` for every test; triage tests use `TestModel`/`FunctionModel`; graph tests keep their triage fake | One backstop for the whole suite, not one file |
| Version | 0.2.0 → 0.3.0 | The exercise's habit |

## Part 1: The agent

1. [x] Read the Pydantic AI docs for the pinned version: `Agent(output_type=...)`
   without a model, `NativeOutput` with Anthropic, `output_validator` and
   `ModelRetry`, `AnthropicProvider(anthropic_client=...)`, `run_sync` inside a sync
   caller, `TestModel`, `FunctionModel`, `ALLOW_MODEL_REQUESTS`, instrumentation
   defaults, the exceptions it raises.
2. [x] `uv add "pydantic-ai-slim[anthropic]>=2.27,<3"`; check it fits our pins
   (`anthropic<3`, `pydantic<3`).
3. [x] `llm/client.py`: `get_async_client()`, the async twin of `get_client()` with the
   same key and telemetry settings.
4. [x] `llm/triage.py`: `triage_agent`, `triage_model()` (lazy, from settings),
   `classify_ticket(..., model=None)` running the agent; errors mapped as above.
5. [x] Validators `money_back_is_billing` and `late_order_is_not_low`. The second needs
   the tool results and today's date: passed as the run's `deps`, not read from
   globals.

## Part 2: Tests and a check

6. [x] `conftest.py`: `ALLOW_MODEL_REQUESTS = False`.
7. [x] `tests/test_triage.py` (rewritten):
   - `TestModel(custom_output_args=...)` returns exactly that classification; a bare
     `TestModel()` returns a schema-valid one;
   - `FunctionModel`: schema-invalid first, valid second → recovers, called twice;
   - `FunctionModel`: valid but `asks_for_refund` with category `technical` → retried
     to `billing`; a late order rated `low` → retried to `medium`;
   - always invalid → `TriageError` after the retry;
   - `triage_agent.model is None`; a real `AnthropicModel` with a dummy key raises
     before any request.
8. [x] Graph and CLI tests unchanged in what they check: the triage fake moves from
   patching `get_client` to passing a `TestModel` (or the `model` fixture keeps its
   role through `triage_agent.override`).
9. [x] Check by hand: a span of a real triage call shows model and tokens, no text.
10. [x] Demo: `fixtures/tickets_orders.json` (late order T-6001) and
    `fixtures/tickets_refunds.json`. Expected: same classifications as before, a late
    order never `low`, a refund ticket always `billing`. **Costs money: ask first.**
11. [x] `make lint`, `make format`, `make test`; README (triage, dependency), docs,
    summary `summary_w10d4.md`; version 0.3.0.
12. [x] **Decision: keep or revert.** Kept (2026-12-02). Keep if telemetry, cost and errors stay as they
    were and the validators catch real misses. Otherwise keep the validators as code
    after `messages.parse` and drop the framework.
13. [ ] Branch and pull request. **Ask first.**

## Changes during implementation

- **Validators fix in code**, decided before implementing: `apply_triage_rules` in
  `policy/triage.py`, called by one output validator; it logs which rule changed
  the answer. No `ModelRetry` for them.
- **Version 2.77.0** of `pydantic-ai-slim` installed; it checks Claude models for
  native output support by name (our `claude-haiku-4-5` is in the list).
- **No `instrument=False` argument** in 2.77: Pydantic AI's spans are off unless
  `Agent.instrument_all()` is called; we never call it.
- **A new async client per call** (`new_async_client`), not cached: `run_sync`
  runs on the thread's event loop, and an async client belongs to its first loop.
- **The banner is off:** `pydantic_ai.BANNER_ENABLED = False`; the CLI owns its
  console.
- **Errors:** `UnexpectedModelBehavior` and `ModelAPIError` become `TriageError`.
  An API error in triage is now a `TriageError`, not an `APIError`; the ticket fails
  the same way.
- **The test fake** (`TriageFake`, the `triage` fixture) is a `FunctionModel`. It
  keeps `outcomes` and `call_count`; `last_prompt` replaces `call_args`. A raw text
  outcome stands for invalid output.
- **`TestModel` with native output needs `custom_output_text`:** a bare `TestModel`
  only fills tool output, so that exercise test is dropped. The profile must claim
  `supports_json_schema_output`.

- **Real run (2026-12-02):** the triage span is the SDK's own
  `anthropic.messages.create` with model, tokens, cost and `gen_ai.output.type: json`
  (native output), no text; no Pydantic AI spans; no ticket text in any exported span
  or log record. T-6001 (late order) `technical`/`high`, T-6002 `medium`, T-6003
  `low`; T-8001 to T-8003 `billing`/`high` with `asks_for_refund`. No rule had to fix
  an answer in this run. About 1,000 input tokens per triage call, as before.

## Expected outcome

- [x] A Pydantic AI agent returns the same `TicketClassification` as before.
- [x] No bound model at import; the model is built at call time from settings.
- [x] An output validator fixes two rules the type cannot express, in code.
- [x] Offline tests with `TestModel`/`FunctionModel`; `ALLOW_MODEL_REQUESTS = False`
      for the whole suite.
- [x] A retry test: bad, then good, called twice.
- [x] Earlier tests still pass; spans carry no ticket text.
- [ ] Work on a branch with an open pull request.

## Detours: exercise parts that should not stay

| Exercise part | Here instead | Why |
| --- | --- | --- |
| A new `typed_agent.py` next to `core.triage`, exported as `typed_triage` | The inside of `classify_ticket` replaced | Two triage paths would drift apart; the graph needs one |
| `TicketTriage` with `suggested_owner` | Our `TicketClassification` | We have no owner field. Team assignment (TODO #15) is better a table from category to team in `policy/`, not a free string from the model |
| The "owner is a single handle" validator | Two validators on our own rules (refund is billing, late order not low) | Ours check rules the prompt already states and the model broke |
| `anthropic_model()` reading `ANTHROPIC_MODEL` from the environment | `triage_model()` from `Settings`, our client | One place for settings and the API key |
| `run_typed.py` | The CLI and a fixture | One way to run tickets |
| The full `pydantic-ai` package | `pydantic-ai-slim[anthropic]` | Only what we use |
| "If you finish early": swap `core.triage` in the graph | That is the plan itself | We have one triage |
| "If you finish early": a `rationale` field | Not built | Text in the output costs tokens and would need a privacy check before it is logged |
| "If you finish early": a prompt-inspecting `FunctionModel` | Not built | `test_prompts.py` already tests the prompt directly |
| "If you finish early": `retries=0` | Read only | One retry is the decision; the experiment shows the trade-off |

Not a detour, though listed under "if you finish early":

- **A second validator with domain knowledge:** both our validators are of this
  kind.

## Open questions

- **Is a framework worth it for one call?** Step 12 decides. If it stays, should the
  query and strategy calls (also structured output) move too, so there is one way?
- **Fix in code or re-prompt?** "A late order is at least medium" could be enforced
  in code without a second call. A re-prompt lets the model reconsider the whole
  answer, but costs a call; code is cheaper and always right for a fixed rule.
- **Team assignment (TODO #15):** a table in `policy/` after triage, or a field the
  model fills and a validator checks?

## Docs

- [Pydantic AI](https://ai.pydantic.dev/)
- [Pydantic AI: output](https://ai.pydantic.dev/output/)
- [Pydantic AI: testing](https://ai.pydantic.dev/testing/)
- [Pydantic AI: Anthropic](https://ai.pydantic.dev/models/anthropic/)
- [Structured outputs with Claude](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
