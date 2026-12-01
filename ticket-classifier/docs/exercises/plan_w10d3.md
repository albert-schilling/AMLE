# W10 D3 - Hooks and a guarded refund plan

Give the classifier its first tool with an effect, `issue_refund`, and put a
checkpoint in front of every tool call: a pre-hook that can veto, a post-hook that
records. Every refund goes to a human; the policy says which human. The tool itself
pays at most once. This closes TODO #14 ("only read-only tools"). Source:
`week-10/day-3/exercise/exercises.md`, mapped onto this app. Career Session day:
Part 1 and the tests first.

```text
use_tools: model ─tool_use─▶ HookedTools ─pre-hooks─▶ McpTools.call ─▶ server
                                  │  refund_guard: veto or allow
                                  └ post-hooks: audit, every call, blocked ones too
```

## What our app lacks today

- **No agent loop:** tools run in the bounded tool-use call of `use_tools` (D1).
- **No refund policy or ledger:** the Week 8 `policy.py` and `Ledger` of the course
  baseline were never ported.
- **No amounts:** `orders.json` has no price. We add `amount_paid`.
- **Triage runs after `use_tools`:** the guard cannot use the priority.
- **A human answers only in `human_review`,** through `interrupt()`, once per ticket.

## Decisions

| Topic | Choice | Why |
| --- | --- | --- |
| Hook types | `tools/hooks.py`: `PreHook` and `PostHook` protocols, a frozen `Hooks(pre, post)`, `run_hooked(name, arguments, execute, hooks) -> ToolCall` | As in the exercise; typed with our `ToolCall`, not dicts |
| Where hooks run | `HookedTools(tools, hooks)`, a `ToolProvider` that wraps `McpTools` | `llm/tool_use.py` does not change; every tool call passes the hooks, as the exercise's `_execute_client_tool` wrap |
| A blocked call | A `ToolCall` with `blocked: str` (the reason); sent back to the model as an error result; triage and reply see it in `<tool_results>` | Data, like a failed call. The model can tell the customer a person will look at it |
| `issue_refund` | A second tool on the order stand-in server (`services/order_status_server.py` → `orders_server.py`): `issue_refund(order_id: str, amount: float)` | The order system owns the money and the effect. One server, because the client takes only one today (TODO #11) |
| Amount | `orders.json` gets `amount_paid` per order; `get_order_status` returns it. The model's amount is a claim: the guard blocks a refund above `amount_paid` or for an unknown order outright (nothing to review), and the server refuses it too | The amount paid is a billing fact, never read from the ticket. Two checks: the guard on our side, the order system on its own |
| Every refund is reviewed | In `use_tools` the guard blocks every valid `issue_refund` and keeps a `RefundRequest(order_id, amount, amount_paid, approver, reason)` in state. The ticket then always goes to `human_review`, which shows the request. On approve, a new node `issue_approved_refund` calls the tool through the same hooks, no model call | No money moves on a model's decision alone. `interrupt()` inside `use_tools` would replay the whole node on resume, model calls included; this keeps one pause per ticket (TODO #18) and makes the paid call deterministic |
| Refund policy | `policy/refunds.py`, a table of plain rules that names the approver: under 500 euros a support lead; 500 or more, or 3 refunds in 90 days, a billing manager. No model, no I/O | Port of the Week 8 table without its auto-approve tier: readable by the policy owner, testable with plain values. Constants in code, not settings: they are business rules |
| `approve_fn` | `RefundApproval`: the guard's question "is this refund approved?"; in the run it answers from state (approved in `human_review` or not) | Injected, as the exercise asks; tests pass a stub |
| Idempotency | Inside the server: a ledger table keyed `refund_key(order_id, amount)`; a repeat is a no-op that returns `skipped` | The tool guarantees "at most once", as the exercise says. A refund belongs to an order |
| Ledger store | SQLite file `output/refunds.db` for the stand-in, in memory in tests | It is another team's stand-in, like `orders.json`; Postgres is ours |
| Audit | `audit_hook(sink)`: records `{tool, arguments, result or blocked}` for every call. In the run the sink is the event log (`events.jsonl`); spans get counts only (`tools.blocked`) | The event log is the per-run record already; amounts and order ids stay out of spans and Loki |
| Offering the tool | `issue_refund` is offered only when `REFUNDS_ENABLED=true` (default false) | The exercise offers it only with a ledger. Off by default: no effect until someone turns it on |
| Prompts | Tool prompt: call `issue_refund` only when the ticket asks for money back for a named order; never guess an amount; look up the order first. Reply prompt: a blocked refund means "a person will review it", never "refunded" | The prompt is the first fence, the guard the real one |

## Part 1: Hooks and a guarded refund

1. [x] `tools/hooks.py`: `PreHook`, `PostHook`, `Hooks`, `run_hooked`. Pre-hooks in
   order; the first block wins and the tool is not called; post-hooks always run.
2. [x] `ToolCall.blocked` (optional reason) in `models/`; `HookedTools`. Needs
   `make reset` (ask first): the state shape changes.
3. [x] `amount_paid` in `fixtures/orders.json`; `get_order_status` returns it.
4. [x] `policy/refunds.py`: `refund_approver(amount, past_refunds_90d) -> Approval`
   (`approver`, `reason`).
5. [x] `refund_guard(get_customer, get_order, approval)`: ignores every tool but
   `issue_refund`. Blocks outright: no or unknown customer, unknown order, amount
   above `amount_paid`. Blocks for review: not yet approved, with a `RefundRequest`.
   Allows: approved.
6. [x] `audit_hook(sink)`.
7. [x] Server: `issue_refund(order_id, amount)` with the ledger; unknown order →
   `found: false`; above `amount_paid` → error; a repeat → `skipped`. Mock refund:
   nothing leaves the process.

## Part 2: Wire it in, and prove it

8. [x] `open_workflow_context` wraps the tools in `HookedTools` with the guard and the
   audit hook; `REFUNDS_ENABLED` decides whether `issue_refund` is offered.
9. [x] State `refund_request: RefundRequest | None`; the router sends a ticket with one
   to `human_review` whatever its priority; `EscalationRequest` shows it; node
   `issue_approved_refund` after an approving review. Graph diagram in
   `docs/workflow.md`.
10. [x] Tests, offline, no key (`tests/test_hooks.py`, `test_refund_policy.py`, the
    server in memory):
    - `run_hooked`: no hooks; a pre-hook blocks and `execute` never runs; post-hooks
      run on both outcomes;
    - the policy table, every rule;
    - the guard: other tools pass untouched (the gotcha); every refund is blocked
      until approved; an unknown order or an amount above `amount_paid` is blocked
      without a `RefundRequest`; the approver follows the policy;
    - the server: a second identical refund is `skipped`, a different amount is not,
      an amount above `amount_paid` is refused;
    - the exercise's arc as one test: small blocked, then approved and paid; large
      blocked, then approved and paid; the same refund again, `skipped`; the audit
      has every call;
    - end to end with a scripted model: a refund request pauses even a low-priority
      ticket, approve pays once, decline pays nothing; `issue_refund` not offered
      when disabled.
11. [x] Demo: `fixtures/tickets_refunds.json` with a small and a large refund for a
    known order, and one above the amount paid, `REFUNDS_ENABLED=true`. **Costs
    money: ask first.**
12. [x] `make lint`, `make format`, `make test`. README (settings, the policy table,
    privacy), `docs/workflow.md`, `TODO.md` (#14 done), summary `summary_w10d3.md`.
13. [ ] Branch and pull request. **Ask first.**

## Changes during implementation

- **No `refund_request` state key:** a blocked call carries a `Block` with its
  `RefundRequest`; `ToolUse.refund_requests` lists them, once each. The state keeps
  the reviewer's answer (`refunds_approved`) and the issued refunds (`refunds`).
- **A separate answer for refunds:** `HumanAnswer.refund_approved`
  (`--approve-refund`, `make approve|decline REFUND=1`). `--approve` still means "a
  human takes over"; the two are independent.
- **Hooks per ticket:** `guarded_tools(tools, customer, record, approved)` wraps the
  context's tools in each node, because the guard needs the ticket's customer and,
  in `issue_refunds`, the approved refunds. The context keeps the plain tools.
- **The order must belong to the customer:** `orders.json` got `customer_id` as well
  as `amount_paid`. Otherwise a ticket could ask for a refund of someone else's
  order. Not found and not this customer's get the same words.
- **The server keeps its name** (`order_status_server.py`), so `.env` keeps working.
  It refuses refunds above what is left of the amount paid, not only above the
  amount paid.
- **The refund rules sit in the tool description** on the server, not in the tool
  prompt: the prompt stays the same whether refunds are offered or not.
- **Audit sink:** the node's stream writer (console and log file), not
  `events.jsonl`; the node updates there already hold every call. The per-call log
  line in `llm/tool_use.py` is gone: the audit replaces it.
- **Router renamed:** `route_by_priority` → `route_after_draft`, as it also checks
  refunds; `route_after_review` sends approved refunds to `issue_refunds`.
- **Span attributes:** `tools.blocked` and `refunds.requested`.
- **Tool prompt:** the D1 role said "only look things up", so the model never asked
  for a refund. It now says a call with an effect files a request that a person
  approves or declines, so call it even if in doubt. 2 of 3 demo refunds asked for.
- **New TODOs:** #43 refund outcomes are not in `results.json`; #44 the approver's
  role is not checked.
- **Every ticket that asks for money back goes to review:** triage answers
  `asks_for_refund`, the router checks it. The demo showed the tool model skips
  refund requests it doubts; a prompt cannot make that reliable. #14 is done.

## Expected outcome

- [x] `run_hooked`: pre-hooks can veto, the tool runs if none did, post-hooks always.
- [x] `refund_guard` blocks every refund until a human approves it, blocks invalid
      ones outright, and ignores every other tool.
- [x] `issue_refund` pays at most once per order and amount, never more than was
      paid; the guard and the ledger answer different questions.
- [x] `audit_hook` records every call, blocked ones included, and changes nothing.
- [x] Every tool call of `use_tools` runs through the hooks; `issue_refund` is offered
      only when enabled.
- [x] Offline tests for the mechanism, the policy, the guard, idempotency, and the
      graph with a refund.
- [x] Earlier tests still pass.
- [ ] Work on a branch with an open pull request.

## Detours: exercise parts that should not stay

| Exercise part | Here instead | Why |
| --- | --- | --- |
| Hooks threaded through `run_agent_loop` and `_execute_client_tool` | `HookedTools` around the tool provider | We have no agent loop |
| `approve_fn` asking a human inside the tool call | Block, keep a `RefundRequest`, pay after `human_review` | A pause inside the tool loop replays model calls on resume |
| Small refunds run without a human | Every refund is reviewed; the policy only names the approver | No money moves on a model's decision alone |
| `issue_refund` in `tools.py` with a hand-written schema | A typed tool on the order stand-in server | Our tools come over MCP; the effect belongs to the system that owns the money |
| Ledger keyed `(customer_id, amount)` | `(order_id, amount)` | A refund is for an order; two orders of the same amount are two refunds |
| `run_hooks.py` | One test with the arc, plus a fixture demo | One way to run things |
| Part 3: `ResearchSubagent` and `research_policy` | Read only, not built | Our retrieval is already a typed step in the graph (`formulate_query → retrieve_knowledge → critique_retrieval`) with a validated `Retrieval`. A subagent would duplicate it with a second, less bounded loop |
| "If you finish early": a hook that rewrites arguments (clamp the amount) | Not built | Paying less than asked without telling anyone is worse than blocking and asking |
| "If you finish early": a metric post-hook | A span attribute `tools.blocked` only | Counts belong in telemetry, which we already have |
| "If you finish early": guard a `close_ticket` | Not built | We have no such tool |

## Open questions

- **Who owns the policy numbers?** 500 euros and 3 refunds in 90 days come from the
  Week 8 baseline, not from us.
- **Does the reviewer's role matter?** The policy names a support lead or a billing
  manager, but `resume` does not know who answers. Show the approver for now; check
  the role when reviews get a queue or UI (TODO #17).
- **Retries:** the ledger stops a second payment by the same server; if the server
  pays but the answer is lost, the next call returns `skipped`, which the reply must
  read as "paid".

## Docs

- [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)
- [LangGraph interrupts](https://langchain-ai.github.io/langgraph/concepts/human_in_the_loop/)
- [Tool use with Claude: handling tool errors](https://platform.claude.com/docs/en/agents-and-tools/tool-use/implement-tool-use)
