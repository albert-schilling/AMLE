# W09 D4 summary - Adaptive retrieval

The classifier now decides per ticket how hard to search the knowledge base, before
it searches. Plan: [plan_w9d4.md](plan_w9d4.md). Diagrams: [workflow.md](../workflow.md).

## What changed

```text
get_customer → choose_strategy ─ direct ───────────────────────────────────────→ triage → …
                      └ retrieve, iterative → formulate_query → retrieve_knowledge → critique_retrieval ─┘
                                                     ▲                                │
                                                     └──── weak, iterative, tries left┘
```

| Strategy | When | Search |
| --- | --- | --- |
| `direct` | the ticket asks nothing a policy answers: thanks, a confirmation, solved | none; triage and reply get no passages |
| `retrieve` | one clear policy question in plain words | one search, even when weak |
| `iterative` | everything else: vague, emotional, several topics, the customer's own account | W9D3's loop, up to `KNOWLEDGE_MAX_ATTEMPTS` |

- **One small model call**, `strategies.choose_strategy`, with structured output
  (`StrategyChoice`). No usable answer (refusal, invalid output, `max_tokens`) means
  `iterative`: a wrong choice searches more, never less. An `APIError` fails the
  ticket, as with the query call.
- **The strategy is part of the retrieval.** `Retrieval.strategy` (default
  `iterative`) is kept by every step. `Retrieval.attempt_limit` gives 1 for
  `retrieve`, so `can_reword` stays the one place that decides between a reword and
  going on. A validator rejects a `direct` retrieval with queries.
- **Graph:** node `choose_strategy` after `get_customer`; router `route_by_strategy`
  returns the strategy as edge label: `direct` → `triage`, the other two →
  `formulate_query`. The reword is still the only cycle.
- **Reply prompt:** a ticket that only thanks or confirms gets a short answer. Before,
  every ticket without passages got "the team is looking into it".
- **Settings:** `STRATEGY_MODEL` (default `MODEL`), `STRATEGY_MAX_TOKENS` (default 50).
- **Telemetry:** span attribute `knowledge.strategy`; a `safe_log` line with the
  strategy; a stream event "choosing retrieval strategy". The strategy is a label, so
  it may leave the process. The critique's log line shows the strategy's limit
  ("attempt 1 of 1" for `retrieve`).
- **Injection:** `WorkflowContext.choose_strategy` (`StrategyChooser` protocol), like
  `write_query`.

## Cost

Per ticket: 1 strategy call, then 0 (`direct`), 1 (`retrieve`) or up to
`KNOWLEDGE_MAX_ATTEMPTS` (`iterative`) query calls, triage and reply. The router
pays off only when `direct` and `retrieve` tickets save more query calls than the
strategy calls cost.

## Mapping onto this app, not detours

The exercise forks after triage; here the fork comes before the search, because our
triage uses the passages. Left out on purpose: `run_router.py` (we run fixtures with
the CLI), the `str` enum (a `Literal`, like `Category`), parsing one word by hand
(structured output), `notes` in the state (log lines and span attributes),
`functools.partial` (the context).

## Tests

- `test_strategies.py`: the call, its settings, the fallback on a refusal and on
  invalid output.
- `test_adaptive_retrieval.py`: the node records the strategy and reports the call;
  the router's three exits and the default; the edges; end to end, `direct` runs none
  of the loop nodes, `retrieve` searches once even when weak, `iterative` still
  rewords.
- `test_models.py`: a `direct` retrieval with a query is rejected; the attempt limit
  per strategy; every step keeps the strategy.
- The fixtures give every earlier test the `iterative` fake, so they take the same
  path as before and see no extra model call.

`make lint` clean; `make test`: 279 passed (unit, PostgreSQL, embedding model).

LangGraph draws two labels with the same target as one edge, so the generated
diagram shows `retrieve` and `iterative` as one arrow to `formulate_query`.

## Not done yet

- **`make reset`** before the next run: the saved `Retrieval` has a new field.
- **Demo run** with `fixtures/tickets_routing.json` (costs money).
- **Branch and pull request.**

## Open questions

- Is the router worth its call? Measure on a labelled set how many searches it saves
  and how often a real question gets `direct` (a false skip: the dangerous error).
- A confidence in `StrategyChoice` ("unsure → `iterative`") could follow if false
  skips show up.
