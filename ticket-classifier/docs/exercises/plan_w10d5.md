# W10 D5 - Integration plan

The exercise adds `stack.py`: it wires the week's pieces (MCP client, hooks, ledger,
subagent, typed triage) into one "classify, then resolve with tools" run, proves it
offline, and ends with a decision guide that maps problems to patterns. Source:
`week-10/day-5/exercise/exercises.md`, mapped onto this app.

## Where we start

**Our assembly already exists: it is the LangGraph workflow.** Every piece of the
week runs in it, in one run per ticket:

| Exercise piece | Here |
| --- | --- |
| MCP client (Day 1) | `use_tools` node, `tools/session.py`, `tools/mcp_tools.py` |
| MCP server (Day 2) | `ticket-classifier mcp-serve` (`tools/server.py`) |
| Hooks: refund guard, audit (Day 3) | `guarded_tools` (`tools/hooks.py`, `tools/refunds.py`) |
| Ledger, idempotent refunds (Day 3) | the order server's SQLite ledger, keyed by request id |
| Typed triage (Day 4) | `triage` node, Pydantic AI agent, rules in `policy/triage.py` |
| `assemble_stack` | `cli/tickets.py` builds the `WorkflowContext` |
| `resolve_ticket` | `runner.run_ticket` |
| `StackResult` | the saved state, `results.json`, the event log |

Our order is the other way round: **tools first, then triage.** Triage reads the
tool results (a late order raises the priority; see `policy/triage.py`), and a
refund request sends the ticket to review. The exercise triages first and lets the
triage "ride alongside" the loop.

What is missing is a **proof that the real pieces compose**. Graph tests use
`FakeTools`; the real order server (with its ledger) is tested on its own, without the
graph. No test runs a ticket through the graph with the real server, guard, audit
and ledger together.

## Decisions

| Topic | Choice | Why |
| --- | --- | --- |
| `stack.py`, `Stack`, `StackResult`, `assemble_stack`, `resolve_ticket` | Not built | The graph, `WorkflowContext` and the runner are the assembly. A second one would drift from it |
| Composition test | One new test file, `tests/test_composition.py`: the real graph, the real order server over an in-memory MCP session (`in_memory_connect`), the refund guard, the audit, the ledger in memory; only the models are faked | Fills the gap above: each piece is tested alone, never all of them together |
| Decision guide | `docs/decisions.md`, linked from the README. The exercise's six rows, each naming our module, plus our own rows for problems we do not solve yet | A reader of the code finds which pattern lives where, and why |
| Demo | `make run` with `fixtures/tickets_refunds.json` and `REFUNDS_ENABLED=true`, no new script. **Costs money: ask first** | One way to run tickets |
| Version | 0.3.0 → 0.3.1 (decided) | Tests and docs only, no new behaviour |

## Part 1: The composition test

1. [x] `tests/test_composition.py`: a fixture that opens the real order server
   (`services/order_status_server.py`) in memory with its ledger in memory, wrapped
   by `guarded_tools` with the audit sink; the context from `make_context`; the
   triage fixture and a scripted tool model asking for `get_order_status`, then
   `issue_refund`.
2. [x] **One ticket through every seam:** the order lookup reaches the server, the
   refund is blocked by the guard and recorded by the audit, the ticket pauses for
   review with one refund to approve, and the ledger holds nothing.
3. [x] **Approved:** after `resume` with the refund approved, the ledger holds one
   refund under the ticket's request id, and the audit shows the paid call.
4. [x] **Paid at most once:** after the saved runs are lost, the same ticket approved
   again: the ledger still holds one refund (`skipped`).
5. [x] **Declined:** no refund in the ledger, the reply still goes out.
6. [x] `make lint`, `make format`, `make test`.

## Part 2: The decision guide

7. [x] `docs/decisions.md`: a table "When you need… | Reach for | Here | Why" with the
   week's six problems:
   - a tool we did not write → MCP client (`use_tools`);
   - a tool must not run unless allowed → pre-tool-use guard (`refund_guard`);
   - at most once → idempotent ledger (request id in the order server);
   - a validated answer → typed output (`TicketClassification`, Pydantic AI);
   - a fixed rule on that answer → code after the model (`policy/triage.py`);
   - to see what happened → audit post-hook, event log, spans.
   Plus the patterns from earlier weeks that the graph uses: human review
   (`interrupt`), saved runs (checkpointer), retrieval with critique, customer memory.
8. [x] Our own rows, for problems we do not solve yet:
   - two MCP servers with the same tool name → a name prefix per server (TODO #11);
   - routing a ticket to a team → a table in `policy/`, not a model field (TODO #15);
   - knowing how good triage is → an eval set with pass rates per model (TODO #23).
9. [x] Link it from the README; README and `docs/workflow.md` checked.

## Part 3: Demo and wrap-up

10. [x] Demo: `fixtures/tickets_refunds.json` with `REFUNDS_ENABLED=true`. Expected:
    refunds pause for review, an approved one is paid once. **Costs money: ask first.**
11. [x] Version 0.3.1, summary `summary_w10d5.md`.
12. [ ] Branch and pull request. **Ask first.**

## Changes during implementation

- **Fixtures shared:** `order_server` and `refunds_enabled` moved to `conftest.py`,
  `ORDERS` to `helpers.py`; `test_refunds.py` and `test_composition.py` both use them.
- **"Paid at most once"** is proven across lost saved runs (a fresh graph, the same
  ledger): a finished run is never run again, so that would prove nothing.
- **The audit** is read from the run's `[custom]` log lines: the audit sink is the
  stream writer, which goes to the console and the log file.
- **Decline:** `issue_refunds` does not run, so the state has no `refunds`; the test
  checks the ledger and the reply instead.

## Expected outcome

- [x] One test runs a ticket through the real graph, the real order server, the guard,
      the audit and the ledger; only the models are faked, offline.
- [x] A guarded refund is proven end to end: blocked and audited, paid once when
      approved, not paid when declined.
- [x] `docs/decisions.md` maps the week's problems to our modules, plus our own rows.
- [x] The whole suite still passes.
- [ ] Work on a branch with an open pull request.

## Detours: exercise parts that should not stay

| Exercise part | Here instead | Why |
| --- | --- | --- |
| `stack.py` with `Stack`, `StackResult`, `assemble_stack`, `resolve_ticket` | The graph, `WorkflowContext`, `run_ticket` | A second assembly next to the graph would drift from it |
| Triage first, the loop "alongside" | Tools first, then triage, then the router | Triage needs the tool results; the router acts on triage |
| `run_stack.py` | `make run` with a fixture | One way to run tickets |
| `ResearchSubagent`, `research_policy` | Not built (decided on Day 3) | Retrieval is a typed, bounded step in the graph |
| Patching `scoutbot.loop._client` | `tool_api`, `ScriptedModel`, the `triage` fixture | Our fakes sit at the same edges |
| `FakeMCP`, `StubKB` | The real order server in memory; `FakeKnowledge` | The real server proves more, at the same speed |
| `assemble_stack(kb=None).subagent is None` | Not needed | No subagent |
| "If you finish early": feed the triage into the resolution | Already so: the router reads triage | Built in by the order of the graph |
| "If you finish early": a read-only stack | `REFUNDS_ENABLED=false` (the default), already tested | One setting, not a second stack |
| "If you finish early": a trace assertion | Span and event log tests exist | Already covered |
| "If you finish early": the decision guide as code | Not built | A lookup function encodes nothing the table does not say |

Not a detour, though listed under "if you finish early":

- **Our own MCP server in the stack:** `mcp-serve` publishes `search_policy` and
  `look_up_customer`. Our client connects to one server today; with two, tool names
  could clash. Read only today: it is TODO #11 (a name prefix per server), and the
  decision guide names it.

## Open questions

- **Should the composition test replace some graph tests with `FakeTools`?** No: the
  fakes stay for single behaviours; the composition test proves the wiring once.

## Docs

- [MCP Python SDK: in-memory testing](https://github.com/modelcontextprotocol/python-sdk)
- [LangGraph: interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [Pydantic AI: testing](https://ai.pydantic.dev/testing/)
