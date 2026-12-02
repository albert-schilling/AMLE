# W10 D4 summary - Triage with Pydantic AI

Triage now runs through a Pydantic AI agent that holds the contract
(`TicketClassification`), retries invalid output once, and fixes two rules in code.
Tests drive it with fake models; no test can reach a real model. Plan:
[plan_w10d4.md](plan_w10d4.md).

## What changed

- **Agent** (`llm/triage.py`): `Agent(output_type=NativeOutput(TicketClassification),
  deps_type=TriageDeps, instructions=TRIAGE_SYSTEM_PROMPT, retries=1)`, no model bound:
  the import needs no API key. `classify_ticket` keeps its signature; the node and
  graph are unchanged.
- **Model per call** (`anthropic_model(name)` in `llm/client.py`): an
  `AnthropicModel` on a new async client with our metadata-only telemetry. New per
  call, as an async client belongs to its event loop.
- **Strategy and query calls too** (TODO #47): Pydantic AI agents with
  `retries=0`, as their fallbacks are safe. The tool loop and the reply stay on the
  SDK: Pydantic AI 2.77 does not map citations on `search_result` blocks.
- **Rules fixed in code** (`policy/triage.py`, run by the agent's output validator):
  a ticket that asks for money back is `billing`; a late order (status
  `processing` or `in_transit`, estimated delivery before today) is at least
  `medium`. No second model call; a log line names the rule that changed the
  answer.
- **Errors:** invalid output twice, a refusal or `max_tokens`
  (`UnexpectedModelBehavior`) become `TriageError`. API errors from either library
  are in `llm.API_ERRORS`; the runner fails the ticket, the next run retries it.
- **Quiet:** Pydantic AI's spans are off (its default), its banner too.
- **Dependency:** `pydantic-ai-slim[anthropic]>=2.27,<3` (2.77.0). Version 0.3.0.

## Mapping onto this app, not detours

We had no hand-written triage plumbing to remove: `messages.parse` already did
structured output. The gain is the validator hook and fake models. Left out on
purpose: a second `typed_agent.py` next to the old triage, `suggested_owner` and
its handle validator (team assignment stays TODO #15), `anthropic_model()` from the
environment, `run_typed.py`, the full `pydantic-ai` package, the `rationale`
field, a prompt-inspecting `FunctionModel` (`test_prompts.py` covers the prompt) and
`retries=0`. Changed on purpose: rules are fixed in code, not with `ModelRetry`.

## Tests

- `test_triage.py`: no model bound; `TestModel` returns exactly the output asked for;
  invalid then valid recovers in two calls; invalid twice raises `TriageError`; a
  real model request raises in tests; the real model comes from the settings; money
  back becomes `billing` and a late order `medium`, each in one call; no late order
  (not due, delivered, failed lookup) keeps `low`; `high` stays `high`; the node's
  prompt; the stream event.
- `conftest.py`: `ALLOW_MODEL_REQUESTS = False` for the whole suite; the `triage`
  fixture is a `TriageFake` (`FunctionModel`) with `outcomes`, `call_count` and
  `last_prompt`.
- Updated: the tests that read the triage prompt, the invalid-output span test, the
  failure log test, the command tests.

`make lint` clean; `make test`: 417 passed.

## Real run

- **Spans:** the triage call is the SDK's `anthropic.messages.create` span: model,
  tokens, cost, `gen_ai.output.type: json`, no text. No Pydantic AI spans. No ticket
  text in any exported span or log record.
- **Orders:** T-6001 (late order) `technical`/`high`, T-6002 `technical`/`medium`,
  T-6003 `billing`/`low`.
- **Refunds:** T-8001 to T-8003 `billing`/`high`, `asks_for_refund`; all paused for
  review, two with a refund to approve.
- No rule had to fix an answer: the model got both rules right this time.

## Decision

**Kept.** Telemetry, cost and errors are unchanged; the rules hold in code even
when the model misses them; tests cannot reach a real model.

## Not done yet

- **Branch and pull request.**

## Open questions

- Team assignment (TODO #15): a table in `policy/` after triage.
