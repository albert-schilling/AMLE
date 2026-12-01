# TODO

Open points for the ticket classifier, checked against the code on 2026-12-01. Done
items are removed; git keeps the history.

## Reply quality (Phase E of `plan_w9d2.md`)

- #1 **Sentence blocks.** One text block per sentence in each `search_result`, so
  `cited_text` quotes the sentence, not the whole passage.
- #5 **Read the drafts again** after one more `make run`.

## Retrieval

- #6 **Score-only critique lets unrelated passages pass.** T-3002 (gift cards) found
  account and billing passages at 0.67 and never reworded; in the demo, T-5003 (a
  returned blender) passed at 0.72 with digital-refund passages, and most replies
  cited nothing. Options: a higher `KNOWLEDGE_MIN_SCORE`, or a model critique. W9D4's
  router does not fix it: an `iterative` ticket with unrelated passages above the
  floor still stops.
- #7 **Does the model query beat the raw ticket text?** `kb-eval` could compare both
  on the labelled questions.
- #8 **Cheaper `QUERY_MODEL`?** Measure cost and query quality on a real run.
- #9 **Measure the strategy router:** searches saved, and false skips (a real question
  routed `direct`) on a labelled set. Decides whether the router stays.
- #42 **One query for two questions.** A chunk holds one rule, so a query that mixes
  two questions scores lower on each. T-7005 ("ship to Norway? how fast is
  express?") found express at 0.78, but the EU-only paragraph stayed at 0.60, below
  the minimum, and the reply said it did not know. Option: one query per question,
  passages merged.

## Tools (MCP)

- #10 **Cite tool results?** The reply states order data from `<tool_results>` without
  a citation. As a search result with source `get_order_status:ORD-1042` it could be
  cited; `build_reply` maps citations to passages only today.
- #11 **Several servers** need a name prefix per tool, so names cannot clash.
- #12 **One call less?** `use_tools` and `choose_strategy` are two small calls per
  ticket with a server; measure whether one call could do both.
- #13 **Customers rarely know their order id.** `list_recent_orders(customer_id)` on
  the server would find it, without a client change; decide first who may see the
  customer id.

## Features

- #15 **Team assignment** is missing (user story 1 asks for team and urgency).
- #17 **Review over the CLI only.** `resume` is fine for one person; real use needs a
  queue or UI that lists paused tickets with their `EscalationRequest`.
- #18 **One question per pause.** A second `interrupt()` in `human_review` would need
  the resume code to answer several questions in order.
- #43 **Refund outcomes are not in `results.json`.** `issue_refunds` keeps them in the
  state and the log only; the reply, drafted before the review, says a person will
  look at the refund even after it was paid.
- #46 **Is a second refund of the same amount on one order a repeat?** The order
  server keys a refund by order and amount, so it pays it at most once, across
  tickets too: in the demo, T-8001 asked again for what T-8021 got, and was
  `skipped`. That stops a complaint sent twice from being paid twice, but also a
  second, real refund of the same amount. Decide with the owner of the order
  system; the reviewer is not told yet that a refund was paid before.
- #44 **The approver's role is not checked.** The policy names a support lead or a
  billing manager; `resume` does not know who answers. Needs the review queue or UI
  of #17.

## Customer memory

- #19 **Retention.** Memories are ticket text, kept forever. Needs a retention rule
  (`created_at` is stored for it, e.g. `MEMORY_RETENTION_DAYS`) and a command that
  deletes one customer's memories on request.
- #20 **Does recall help?** Over a mixed run, count how often it finds something and
  read those replies. Then tune `MEMORY_MIN_SCORE` (0.6 is a reasoned guess, not
  measured).
- #21 **Should triage and the reviewer see the history?** A third message about the
  same refund may deserve a higher priority; `EscalationRequest` could show the
  recalled tickets. Today only the reply gets them.

## Quality

- #23 **No evals for triage.** Unit tests mock the model; nothing measures how well
  real triage classifies (a labelled ticket set, pass rates per model). `kb-eval`
  covers retrieval only. In the demo the same text was `high` as T-5002 and `medium`
  as T-5004.
- #24 **Prompt:** no examples of the expected output; no test with real
  prompt-injection attempts (`test_prompts.py` only checks that the ticket is tagged).

## Observability (from the W8D5 review)

Correct metrics:

- #27 **Ticket error rate** comes from span metrics; compute it from
  `tickets_runs_total`, so reruns of finished tickets do not dilute it.
- #29 **Custom `OTEL_SERVICE_NAME`** breaks the dashboards: they hardcode
  `ticket-classifier`.

Tests:

- #32 Client test: the real HTTP request has no `traceparent` header.

Refactor:

- #36 One naming style for attributes: `ticket_id`, `run_mode` vs `ticket.status`,
  `ticket.reused`. Update collector, dashboards and README with it.

## Stand-ins

- #38 **Customers from a JSON file** (`fixtures/customers.json`): replace the body of
  `get_customer` with a database or API call.
- #39 **One SQLite file for saved runs**: fine for one process; parallel runs need a
  server-backed checkpointer (e.g. Postgres, which the knowledge base already runs).

## Ideas

- #40 Visualise imports, dependencies and the folder structure.

## Overview

The open items by number, once by criticality and once by size. Numbers stay when
items are done, so references keep working.

### By criticality

- **Critical** (wrong output or privacy today): 6 unrelated passages pass, 19 memory
  retention, 23 no triage evals.
- **High** (missing requirement, wrong numbers, risk): 15 team assignment, 24 prompt
  examples and injection tests, 27 ticket error rate.
- **Medium** (quality, cost, test gaps): 1 sentence blocks, 7 model query vs raw text, 8
  cheaper query model, 9 measure the router, 10 cite tool results, 12 one call less, 13
  list recent orders, 20 does recall help, 21 history for triage and reviewer, 29 custom
  service name, 32 traceparent test, 42 one query for two questions, 43 refund outcomes
  in results, 44 approver role, 46 refund repeat key.
- **Low** (later, or only with a new need): 5 read drafts again, 11 several servers, 17
  review queue or UI, 18 several questions per pause, 36 attribute naming, 38 customers
  from a database, 39 Postgres checkpointer, 40 visualise imports.

### By size

- **Medium** (a few files, or a measurement with real runs): 1 sentence blocks, 5 read
  drafts again, 6 unrelated passages, 7 model query vs raw text, 8 cheaper query model,
  9 measure the router, 10 cite tool results, 11 several servers, 12 one call less, 20
  does recall help, 21 history for triage and reviewer, 27 ticket error rate, 29 custom
  service name, 32 traceparent test, 42 one query for two questions, 43 refund outcomes
  in results, 46 refund repeat key.
- **Large** (many files, new data or a design decision first): 13 list recent orders, 15
  team assignment, 17 review queue or UI, 18 several questions per pause, 19 memory
  retention, 23 triage evals, 24 prompt examples and injection tests, 36 attribute
  naming, 38 customers from a database, 39 Postgres checkpointer, 40 visualise imports,
  44 approver role.
