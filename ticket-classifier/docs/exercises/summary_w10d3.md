# W10 D3 summary - Hooks and a guarded refund

The classifier has its first tool with an effect, `issue_refund`, and every tool call
now passes hooks. No money moves unless a person approved that exact refund. Plan:
[plan_w10d3.md](plan_w10d3.md). Diagrams:
[workflow.md](../workflow.md#hooks-and-refunds).

## What changed

```text
use_tools ─▶ guarded_tools ─pre: refund guard─▶ order server
                 └ post: audit (every call, blocked ones too)

draft_reply ─ high priority or refund to approve ─▶ write_pending_memory ─▶ human_review
human_review ─ refunds approved ─▶ issue_refunds ─▶ write_memory
```

- **Hooks** (`tools/hooks.py`): `PreHook` returns a `Block` or None, `PostHook` sees
  the `ToolCall`; `run_hooked` runs them around a call; `HookedTools` wraps a tool
  provider and can hide a tool. `audit_hook` records every call.
- **Refund guard** (`tools/refunds.py`): ignores every other tool. Refuses outright
  without a known customer, for an order not found or not this customer's, or above
  `amount_paid`. A valid refund is blocked with a `RefundRequest` until approved.
  `guarded_tools` builds the tools of one ticket; `issue_refund` is hidden unless
  `REFUNDS_ENABLED=true`.
- **Policy** (`policy/refunds.py`): every refund needs a person; a support lead below
  500 euros, a billing manager from 500 euros or for 3 or more refunds in 90 days.
- **Order server:** `issue_refund(order_id, amount)` with a SQLite ledger
  (`output/refunds.db`): at most once per order and amount (again: `skipped`), never
  more than is left of the amount paid. `orders.json` has `customer_id` and
  `amount_paid`; `get_order_status` returns them.
- **Graph:** a ticket with a refund to approve pauses whatever its priority; the
  review shows the refunds; `issue_refunds` pays the approved ones through the same
  guard, without a model call. Routers: `route_after_draft` (renamed from
  `route_by_priority`) and `route_after_review`.
- **Models:** `Block`, `RefundRequest`, `Approver`; `ToolCall.blocked`;
  `ToolUse.blocked` and `refund_requests`; state `refunds_approved` and `refunds`;
  `HumanAnswer.refund_approved`; `EscalationRequest.refunds`.
- **CLI:** `resume --approve-refund`; `make approve|decline TICKET=... REFUND=1`.
- **Prompts:** a blocked call goes back to the model as an error ("Blocked: ...");
  triage and the reply read "blocked: ..." and must never say it was done.
- **Telemetry:** span attributes `tools.blocked` and `refunds.requested`.

## Mapping onto this app, not detours

No agent loop, so the hooks wrap the tool provider instead of `_execute_client_tool`.
The approval does not pause inside the tool loop: the refund is blocked, the ticket
pauses in `human_review`, and `issue_refunds` pays after. Every refund is reviewed, no
small ones paid on their own. `issue_refund` lives on the order server, keyed by
order and amount. Left out: `run_hooks.py` (one test runs the arc), the subagent
(Part 3, our retrieval steps already do it), a hook that lowers the amount, a metric
post-hook (span attributes instead), and guarding `close_ticket` (no such tool).

## Tests

- `test_hooks.py`: no hooks, a block stops the tool, the first block wins, post-hooks
  see both outcomes, the audit entry, `HookedTools` and a hidden tool.
- `test_refund_policy.py`: every rule of the table and the reasons.
- `test_refunds.py`: the guard (other tools pass, a valid refund waits, the billing
  manager for large ones, the approved refund passes and only that one, six ways to
  be refused, a failed lookup, hidden unless enabled); the real order server in
  memory (owner and amount paid, once per order and amount, not more than is left,
  unknown order); the exercise's arc with guard, ledger and audit; the graph (a
  refund pauses a low-priority ticket, approved is paid once, declined is not paid,
  not offered when disabled).
- Updated: routing, args, CLI, tool-use node and telemetry tests.
- By hand, over stdio: the order server lists both tools and returns owner and
  amount paid.

`make lint` clean; `make test`: 396 passed.

## Demo

Five paid runs of `fixtures/tickets_refunds.json` (new ids each time), the order
server in `.env`, `REFUNDS_ENABLED=true`:

| Tool prompt | Refund asked for |
| --- | --- |
| "Only look things up" (from D1) | 0 of 3, twice |
| "requests wait for approval, so make them" | 1 of 3 |
| the same, "even if you doubt them" | 0 of 3: the model left it to "a person later" |
| "the call files a request that a person approves or declines; call it, even if you doubt the request" | 2 of 3 |

Last run: T-8041 (20 euros) waits for a support lead, T-8042 (649 euros) for a
billing manager; T-8043 (100 euros for a 24.50 order) was not asked for. Replies
say a person reviews the refund, never that it was paid. T-8021, approved with
`REFUND=1`: paid once, in `output/refunds.db`.

The tool model does not always make a request it doubts; such a ticket reaches a
person only if triage rates it high. The tool-use loop now logs the model's last
text on debug level, to see why it stopped.

## After the demo: every refund request goes to review

Triage now answers `asks_for_refund` (structured output, required): true if the
customer asks for money back in any form. The router sends such a ticket to review
whatever its priority, so a refund the tool model did not ask for still reaches a
person; the review question says no refund was requested. Tickets paused before
this change lack the field: `make reset` before resuming them.

## After the demo: one refund request per ticket (TODO #46)

The server first keyed a refund by order and amount, across tickets: T-8001 asked
again for what T-8021 got and was `skipped`, with no word to the reviewer. That also
stops a second, real refund of the same amount. Now:

- `issue_refund(order_id, amount, request_id)`: the server pays each request id at
  most once and never more than is left of the amount paid.
- `issue_refunds` sends `RefundRequest.request_id(ticket_id)` (ticket, order,
  amount). `HookedTools` offers the model the tool without `request_id`.
- `get_order_status` returns `refunded`; the guard refuses more than is left, and
  `RefundRequest.refunded_before` shows the reviewer what was refunded before.
- The log counts paid, already paid before (`skipped`) and not paid separately.

## Not done yet

- **Branch and pull request.**

## Open questions

- Who owns the policy numbers (500 euros, 3 refunds)?
- The approver's role is shown but not checked (TODO #44).
- Refund outcomes are not in `results.json` (TODO #43).
- Who decides that two tickets ask for the same refund? Today the reviewer, from
  `refunded_before` in the review.

