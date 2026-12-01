# TODO

Open points for the ticket classifier, checked against the code on 2026-12-01. Done
items move to the bottom.

## Reply quality (Phase E of `plan_w9d2.md`)

- #1 **Sentence blocks.** One text block per sentence in each `search_result`, so
  `cited_text` quotes the sentence, not the whole passage.
- #4 **Chunks end at sentence boundaries** (W09 D1 chunker), then re-index and re-run
  `kb-eval`.
- #5 **Read the drafts again** after one more `make run`.
- #41 **The date makes the reply guess months.** T-1005 says "renewed on the 3rd,
  downgraded on the 1st"; the reply made it "December 1st". Tell it to keep dates as
  the ticket gives them.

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
- #14 **Only read-only tools.** A tool with an effect (e.g. a refund) needs a guard
  before it may be offered.

## Features

- #15 **Team assignment** is missing (user story 1 asks for team and urgency).
- #17 **Review over the CLI only.** `resume` is fine for one person; real use needs a
  queue or UI that lists paused tickets with their `EscalationRequest`.
- #18 **One question per pause.** A second `interrupt()` in `human_review` would need
  the resume code to answer several questions in order.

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

- #35 Move OTel out of `cli/main.py`, e.g. into a `command_span()` helper.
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
  examples and injection tests, 27 ticket error rate, 41 reply guesses months.
- **Medium** (quality, cost, test gaps): 1 sentence blocks, 4 chunks at sentence
  boundaries, 7 model query vs raw text, 8 cheaper query model, 9 measure the
  router, 10 cite tool results, 12 one call less, 13 list recent orders, 20 does
  recall help, 21 history for triage and reviewer, 29 custom service name,
  32 traceparent test.
- **Low** (later, or only with a new need): 5 read drafts again, 11 several servers,
  14 guard for write tools, 17 review queue or UI, 18 several questions per pause,
  35 OTel out of `cli/main.py`, 36 attribute naming, 38 customers from a database,
  39 Postgres checkpointer, 40 visualise imports.

### By size

- **Small** (one or two files, a test): 41 reply guesses months.
- **Medium** (a few files, or a measurement with real runs): 1 sentence blocks,
  4 chunks at sentence boundaries, 5 read drafts again, 6 unrelated passages,
  7 model query vs raw text, 8 cheaper query model, 9 measure the router, 10 cite
  tool results, 11 several servers, 12 one call less, 20 does recall help,
  21 history for triage and reviewer, 27 ticket error rate, 29 custom service name,
  32 traceparent test, 35 OTel out of `cli/main.py`.
- **Large** (many files, new data or a design decision first): 13 list recent
  orders, 14 guard for write tools, 15 team assignment, 17 review queue or UI,
  18 several questions per pause, 19 memory retention, 23 triage evals, 24 prompt
  examples and injection tests, 36 attribute naming, 38 customers from a database,
  39 Postgres checkpointer, 40 visualise imports.

## Done

- #25 dropped: the workflow takes a ticket of any length; the ticket system limits it.
- Small items 2, 3, 16, 22, 26, 28, 30, 31, 33, 34, 37: the reply cites every
  policy it states; a quote cited twice is listed once; triage gets today's date
  and a late order is at least `medium`; memory lines cut to
  `MEMORY_TEXT_MAX_CHARS`; a rejected resume opens no ticket span; an error leaving
  a ticket span sets `ticket.status=failed`; the collector drops the
  `gen_ai.server.*` gauges; the debug test restores the log level; a test that an
  unknown customer id stays out of Loki; upper bounds for five dependencies.
- Week 7 agent loop removed; the app is the LangGraph workflow only.
- Pause for a human with `interrupt()`, resume from a second process.
- A finished ticket is not run again; a crashed run continues where it stopped.
- No classification (refusal, `max_tokens`) fails the ticket instead of the batch.
- Draft reply with citations (W9D2, user story 2).
- Token usage and cost: the instrumentation exports `gen_ai.usage.*`; the collector
  turns it into metrics and the dashboard has a cost panel.
- Retrieval loop with a bound (W9D3) and the review in `review_rag.md`, all items done.
- W8D5 batch 1 (privacy and crashes) and the safe log check.
- Tools over MCP (W10D1): a stand-in order server, one session per command, tool
  calls bounded, failures as data, results for triage and the reply.
- Customer memory (W9D5): recall after `get_customer`, write before `END`, scoped by
  customer, written once per ticket, background for the reply.
- Packages by role: `cli/`, `workflow/`, `llm/`, `observability/`, `data/`.
  `telemetry.py` split into `setup`, `logs`, `spans`; `commands.py` into
  `cli/tickets.py` and `cli/kb.py`; `trace.py` is `observability/event_log.py`,
  `TRACE_FILE` is `EVENT_LOG_FILE`. Every model call is in `llm/`.
- Structure review: the runtime context in `nodes/`, so `workflow/` re-exports and
  imports go one way; one embedding model per command for both stores; shared
  `database.py` with `DatabaseNotConfiguredError`; every node sends events through
  `runtime`; model names decided in `Settings`; `tools/` split into `session.py` and
  `mcp_tools.py`; prompts one file per call in `llm/prompts/`.
- The reply gets today's date and a rule to compare dates with it, so a passed
  delivery date reads as late (T-6001 said "estimated to arrive").
- The reply prompt forbids channels and steps no source gives (T-6001's "tracking
  link in your email") and talk about its inputs (T-5003's "the search results I
  have access to").
- A paused ticket is remembered before the pause (`write_pending_memory`, `in
  review`); the answer replaces the line. Found in the demo: T-5002 missed T-5001.
- Demo runs of W9D4 (routing), W9D5 (memory across processes) and W10D1 (order
  server) on 2026-12-01: 67 model calls, about 0.06 USD. Findings fixed below or open above.
- `KNOWLEDGE_DATABASE_URL` is `DATABASE_URL`: the memory uses the database too.
- Names: `TriageState` is `TicketState` (and `TicketUpdate`); retrieval state in
  `models/retrieval.py`; package `data/` is `storage/`; `observability/setup.py` is
  `otel.py`; test files named after what they test.
