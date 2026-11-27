# W09 D4 - Adaptive retrieval plan

Decide per ticket how hard to search: a thank-you skips retrieval, a clear policy
question searches once, an oblique one gets the W9D3 loop. Source:
`week-09/day-4/exercise/exercises.md`, mapped onto this app.

```text
get_customer → choose_strategy ─ direct ─────────────────────────────────────────────┐
                    │                                                                ▼
                    └ retrieve / iterative → formulate_query → retrieve_knowledge → critique_retrieval ─ done → triage → draft_reply → …
                                                  ▲                                   │
                                                  └──── weak, iterative, tries left ──┘
```

## Decisions

| Topic | Choice | Why |
| --- | --- | --- |
| Fork position | After `get_customer`, before `formulate_query` | Our retrieval runs before triage (triage uses the passages); the exercise forks after triage because its loop comes later |
| `direct` target | `triage` | Triage and the reply still run, with no passages |
| Names | Node `choose_strategy`, router `route_by_strategy`, type `RetrievalStrategy` | "classify" already means triage here; the exercise's `classify_query` would mix the two |
| Strategy type | `Literal["direct", "retrieve", "iterative"]` in `models/` | Like `Category` and `Priority`; a plain string in the checkpoint, as the exercise's `str` enum |
| Where it lives | Field `strategy` on `Retrieval`, set by `with_strategy` | The strategy is part of the retrieval; `can_reword` reads it, so the decision stays in one place |
| Model call | Structured output, `StrategyChoice(strategy)`, like `SearchQuery` | A typed answer instead of parsing one word |
| Safe default | `iterative` on a refusal, invalid output or `max_tokens`; also when `strategy` is missing | A wrong router should search harder, never skip a real question |
| `APIError` | Fails the ticket, like `write_query` | The next model call would fail too |
| Settings | `STRATEGY_MODEL` (default `MODEL`), `STRATEGY_MAX_TOKENS` (default 50) | Same pattern as the query call; JSON needs more than the exercise's "low teens" |
| Injection | `WorkflowContext.choose_strategy`, a `StrategyChooser` protocol | Like `write_query`; tests pass a fake |
| Privacy | The strategy is a label: safe for Loki and spans | It holds no ticket text |

## Part 1: The strategy call

1. [ ] `RetrievalStrategy` and `StrategyChoice` in `models/`; settings
   `STRATEGY_MODEL` and `STRATEGY_MAX_TOKENS`, both in `.env.example`.
2. [ ] `prompts.py`: `STRATEGY_SYSTEM_PROMPT` describes the three strategies with one
   example each; when unsure, `iterative`. Ticket last and untrusted, as everywhere.
3. [ ] `strategies.py`: `choose_strategy(ticket) -> RetrievalStrategy`, with the
   fallback to `iterative` and a console log line naming the reason.

## Part 2: The fork in the graph

4. [ ] `Retrieval.strategy: RetrievalStrategy | None = None` and `with_strategy`.
   `can_reword` returns False for `retrieve`: one search, then on, even when weak.
   `iterative` keeps W9D3's behaviour. Needs `make reset` (ask first).
5. [ ] Node `choose_strategy`: calls `context.choose_strategy`, writes
   `retrieval.with_strategy(...)`, sends a stream event, `safe_log` line with the
   strategy.
6. [ ] Router `route_by_strategy`: `direct` → `triage`, `retrieve` and `iterative` →
   `formulate_query`, anything else → `formulate_query`. Labels in `nodes/names.py`.
7. [ ] `critique_retrieval` log text: a weak `retrieve` result says "single search:
   the reply goes on without sources" (it asks `can_reword`, so this comes free).
8. [ ] Wire it. The back-edge stays the only cycle; check the mermaid diagram.
9. [ ] Reply prompt: a ticket that asks nothing (thanks, confirmation) gets a short
   answer, not "the team is looking into it". Today's `REPLY_SOURCES` rule would say
   that for every `direct` ticket.
10. [ ] Span attribute `knowledge.strategy`; monitoring README: a TraceQL query per
    strategy.
11. [ ] Demo: `fixtures/tickets_routing.json` with one ticket per strategy (thank-you,
    "how long do refunds take?", an oblique account question). Run with
    `uv run ticket-classifier run fixtures/tickets_routing.json`. **Costs money: ask
    first.**
12. [ ] Tests, offline. The `workflow_context` fixture gets a fake returning
    `iterative`, so earlier tests take the same path and the call counts stay.
    Assert:
    - the node records the strategy;
    - `route_by_strategy`'s three exits and the fallback for a missing strategy;
    - `can_reword` is False for a weak `retrieve` result, unchanged for `iterative`;
    - end to end: `direct` runs none of the three loop nodes, `retrieve` searches
      exactly once, even when weak;
    - `choose_strategy` falls back to `iterative` on a refusal or invalid output;
    - the graph still has exactly one cycle.
13. [ ] `make lint`, `make format`, `make unit-test`. README (graph, settings, cost:
    one more small call per ticket, minus the query calls `direct` saves), AGENTS.md
    cost line, `conventions.md` if a rule is new.
14. [ ] Branch and pull request. **Ask first.**

## Expected outcome

- [ ] `RetrievalStrategy` names `direct`, `retrieve`, `iterative`.
- [ ] `choose_strategy` returns one of them from a cheap call and falls back to
      `iterative`.
- [ ] `Retrieval` has the strategy; a new run starts without one (the router treats
      that as `iterative`).
- [ ] `choose_strategy` is injected through the context and records the strategy.
- [ ] `route_by_strategy` covers its three exits and the fallback.
- [ ] A weak `retrieve` result goes on without a reword; `iterative` is unchanged.
- [ ] A `direct` ticket skips query, search and critique.
- [ ] Exactly one cycle: `critique_retrieval → formulate_query`.
- [ ] The demo shows all three strategies.
- [ ] Offline tests with an `iterative` fake in the fixture and `direct` / `retrieve`
      fakes for the routing cases.
- [ ] Earlier tests pass; work on a branch with an open pull request.

## Detours: exercise parts that should not stay

| Exercise part | Here instead | Why |
| --- | --- | --- |
| `run_router.py` script | A fixture file and the CLI, as in W9D3 | One way to run tickets; the console already shows each step |
| `str` enum `QueryRoute` | `Literal` type | Project convention for labels |
| One-word reply, parsed by hand | Structured output | Already used for triage and queries |
| `notes` in the state | Log lines and span attributes | The state holds data, not a run log |
| `functools.partial` injection | `WorkflowContext` | Our injection pattern since W9D1 |
| "If you finish early": route off triage | Not possible without moving triage before retrieval | Our triage needs the passages |
| "If you finish early": a `memory` route | Not a route | W9D5 makes memory background for every strategy |

Worth keeping beyond the exercise: "Measure the routing". A `direct` that should have
searched (a false skip) is the error that decides whether the router stays. Log the
strategy per ticket and count false skips on a labelled set before trusting it.

## Open questions

- Is the router worth its extra call? It saves 1 to 3 query calls only for `direct`
  tickets; `retrieve` saves rewords only on weak results.
- A confidence gate ("unsure → `iterative`") could go into `StrategyChoice` later.

## Docs

- [Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)
- [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
