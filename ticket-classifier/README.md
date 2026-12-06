# Ticket Classifier

Classifies support tickets into a category (`billing`, `technical`, `account`, `other`)
and a priority (`low`, `medium`, `high`) with Claude, as a LangGraph workflow:

```
START → get_customer → recall_memory → use_tools → choose_strategy ─ direct ───────────────────────────────────────────────────────────────────┐
                                                          │                                                                                    ▼
                                                          └ retrieve, iterative → formulate_query → retrieve_knowledge → critique_retrieval → triage → draft_reply → review needed? → write_pending_memory → human_review ─┬→ write_memory → END
                                                                                        ▲                                       │                                       else → mark_handled ───────────────────────────────┘
                                                                                        └──── weak, iterative, attempts left ───┘
```

Diagrams of the workflow, the search, the customer memory, the tool calls and a
ticket's run:
[docs/workflow.md](docs/workflow.md). Which pattern solves which problem, and where
it lives: [docs/decisions.md](docs/decisions.md).

- `get_customer` reads the customer from `CUSTOMERS_PATH` (if the ticket has an id).
- `recall_memory` recalls the customer's earlier tickets that fit this one (see
  [Customer memory](#customer-memory)). `draft_reply` gets them as background.
- `use_tools` lets Claude call tools of a connected MCP server, e.g. an order's
  status (see [Tools](#tools-mcp)). Triage and the reply get the results. No server
  configured: no tools, no call.
- `choose_strategy` asks Claude how hard to search: `direct` (the ticket asks
  nothing a policy answers, e.g. a thank-you) skips the search, `retrieve` (one
  clear policy question) searches once, `iterative` searches with rewords. No usable
  answer means `iterative`: a wrong choice searches more, never less.
- `formulate_query` asks Claude for a short search query (a few keywords naming the
  policy topic). `retrieve_knowledge` searches it (see
  [Knowledge base](#knowledge-base)). `critique_retrieval` checks the result without
  a model call: did a passage pass `KNOWLEDGE_MIN_SCORE`? If not, Claude rewords the
  query, shown the failed queries and what they found, and the search runs again, up
  to `KNOWLEDGE_MAX_ATTEMPTS` searches (default 3). Then `triage` gets the passages
  of the last search, or none. No usable query falls back to the ticket text.
- `triage` makes one structured-output call to Claude through a Pydantic AI agent
  (`output_type=TicketClassification`, native structured output). Invalid output
  is retried once. Two rules the type cannot express are then fixed in code, with
  no second call: a ticket that asks for money back is `billing`; a late order (a
  tool result still on its way after its estimated delivery) is at least `medium`.
  No valid classification (refusal, `max_tokens`, invalid twice) fails the ticket;
  the next run retries it.
- `draft_reply` makes a second call and drafts a reply to the customer from the
  passages, with the API's citations: `[1]` after each cited part and the sources at
  the end. Without passages the reply cites nothing and states no policy. The draft
  is never sent; a person does that. No usable reply fails the ticket; the next run
  continues at `draft_reply` and keeps the saved classification.
- `human_review` pauses the run until a person answers (see below).
- `write_pending_memory` remembers a high-priority ticket before it pauses, as
  `in review`, so a follow-up during the review sees it.
- `write_memory` remembers the finished ticket for its customer, with its outcome.
- Each ticket is its own thread; runs are saved in SQLite and survive a crash or exit.
- Every workflow event (node update, pause, finish) is appended as one JSON line to
  `EVENT_LOG_FILE` (default `output/events.jsonl`), with `ticket_id`, `node`,
  `event` and `data`. This file holds ticket, customer and reviewer text; it stays
  local and is not sent to the monitoring stack. The graph is saved as mermaid to `GRAPH_PATH`.

## Setup

```sh
make setup                      # uv sync
cp .env.example .env            # then set ANTHROPIC_API_KEY and DATABASE_URL
cp database/.env.example database/.env   # then set POSTGRES_PASSWORD
make db-up                      # PostgreSQL with pgvector on localhost:5432
make kb-index                   # embed the knowledge base; downloads the model once
```

## Usage

```sh
make run                        # uses TICKETS_PATH
uv run ticket-classifier run path/to/tickets.json
uv run python -m ticket_classifier run   # same program, without the console script
```

Calls the Anthropic API and may incur charges: per ticket one strategy call, zero
(`direct`), one (`retrieve`) or up to `KNOWLEDGE_MAX_ATTEMPTS` (`iterative`) query
calls, one triage call and one reply call. With an MCP server configured, one tool
call more, plus one per round of tool calls. Memory makes no model call.
`fixtures/tickets_agentic.json` shows the search loop: a venting ticket that needs a
better query, and a question the policies do not cover.
`fixtures/tickets_routing.json` has one ticket per strategy.
`fixtures/tickets_memory.json` has two related tickets of one customer and the same
words from another: the second recalls the first, the third recalls nothing.
`fixtures/tickets_orders.json` needs the order server (see [Tools](#tools-mcp)): an
order on its way, an unknown order, and a ticket that needs no tool.

### Human review of high-priority tickets and refunds

A high-priority ticket, one that asks for money back, or one with a refund to
approve, pauses in `human_review` (`interrupt()`) and waits for a
person. The run is saved in `CHECKPOINT_PATH` (SQLite, default `output/checkpoints.db`),
so the process can exit. The run log shows what the reviewer needs (ticket, customer,
classification, the policy passages triage saw, the draft reply) and the command to
answer:

```sh
uv run ticket-classifier resume T-3 --approve --note "Dana takes it"
uv run ticket-classifier resume T-3 --decline --note "Bot can answer"
make approve TICKET=T-3 NOTE="Dana takes it"   # same, via make
make decline TICKET=T-3 NOTE="Bot can answer"
make decline TICKET=T-3 REFUND=1               # no takeover, but issue the refunds
make decline TICKET=T-3 REFUND_ORDER=ORD-1043 REFUND_AMOUNT=649   # enter a refund
```

`--approve-refund` (`REFUND=1`) issues the refunds the ticket waits for; without
it, none is paid. `--refund ORDER_ID AMOUNT` (`REFUND_ORDER`, `REFUND_AMOUNT`)
issues a refund the reviewer enters, e.g. when the model requested none. Both are
independent of `--approve` and `--decline`, and both pass the same guard.

A resume needs only the ticket id (the saved run has the ticket), finishes only that
ticket, makes no model call (the reply is drafted before the pause), writes the
ticket's memory and adds its result to `results.json` without removing the others. `--approve` gives `escalated: true` with
the note as reason, `--decline` gives `escalated: false`. Paused tickets are not in
`results.json` until they are answered; a normal run leaves them paused.

A second `run` does not classify finished tickets again: it reuses their saved result
(no model call) and continues crashed runs where they stopped. To classify everything
again, run `make reset` (deletes saved runs, event log, results and the refund ledger of
the order server stand-in; paused tickets are lost; customer memories stay).

While a run works, nodes emit progress events (e.g. `calling model`), logged as
`[custom]` lines. `LOG_LEVEL=DEBUG` also logs every state update.

Exit code: `0` every ticket got a result or is paused for a human, `1` some tickets
failed (the rest are still saved), `2` input could not be loaded, the knowledge base
is not ready, the configured MCP server does not start, or the ticket to resume has
no paused run.

`run` checks before the first ticket, so no API call is spent: `ANTHROPIC_API_KEY`
set, database reachable, model downloaded, index built. Each missing piece stops with
exit code `2` and names the fix (`make db-up`, `make kb-index`). `resume` needs no
key, but the database and the embedding model: it writes the ticket's memory. An
invalid setting (e.g. `LOG_LEVEL=LOUD`) stops at startup with a traceback.

**Input** (`fixtures/tickets.json`): list of `{"id", "text", "customer_id"?}`.
Customers are read from `CUSTOMERS_PATH` (JSON object keyed by customer id).

**Output** (`output/results.json`, git-ignored):

```json
[{"ticket_id": "T-1", "customer_id": "1001", "category": "billing",
  "priority": "high",
  "reply": {"text": "... are refunded in full. [1]\n\nSources:\n[1] billing.md, part 4",
            "citations": [{"source": "billing.md", "ordinal": 4,
                           "quotes": ["... refunded in full."]}]},
  "escalated": false, "escalation_reason": null}]
```

`quotes` holds the `cited_text` the API returned for each citation.

## Knowledge base

Policy documents in `KNOWLEDGE_BASE_PATH` (default `data/knowledge_base/`, one `.md`
file per policy) are cut into one chunk per paragraph (each states one rule;
headings are left out), embedded locally with fastembed
(`BAAI/bge-small-en-v1.5`, 384 dimensions, no PyTorch, no API) and stored in
PostgreSQL with pgvector ([database/docker-compose.yml](database/docker-compose.yml)).

```sh
make db-up / db-down / db-check   # start, stop (data is kept), check pgvector
make kb-index                     # embed; skipped if the documents are unchanged
make kb-eval                      # compare chunk settings on labelled questions
```

- A paragraph over `CHUNK_SIZE` words (default 60; the longest has 55) is cut into
  windows sharing `CHUNK_OVERLAP` words. Paragraphs beat word windows on the
  labelled questions: hit@1 0.84 instead of 0.75, and at the minimum score 91% of
  the answers kept instead of 84%.
- One index per model and chunk setting (`CHUNK_SIZE`, `CHUNK_OVERLAP`), so settings
  sit side by side. `kb-index` stores a hash of the documents and the chunking rules,
  and embeds only when it changed.
- `retrieve_knowledge` embeds the search query and takes the `KNOWLEDGE_TOP_K` closest
  chunks by cosine similarity (`<=>`, exact search). Passages below
  `KNOWLEDGE_MIN_SCORE` (default 0.65) are left out and only counted; the prompt
  says passages can be unrelated.
- Only `kb-index` may download the model (to `EMBEDDING_CACHE_PATH`); `run` loads it
  from there. Hugging Face telemetry is turned off.
- Telemetry gets passage and dropped counts, citations (`refunds.md#2`), scores,
  the number of searches and the verdict, and for the reply its citation count and
  sources; never passage, ticket, query or reply text.
- `kb-eval` measures hit@1, hit@3 and mean reciprocal rank for vector search and
  PostgreSQL full-text search, on `data/eval/knowledge_questions.json` (44
  answerable questions, 8 without an answer). Each setting
  gets its own index; `run` keeps using the configured one. It also compares minimum
  scores (`--thresholds`): answers kept versus unanswerable questions left without
  a passage.

Results of the experiments (chunk sizes, minimum score, column types, full-text
search, HNSW): [docs/exercises/plan_w9d1.md](docs/exercises/plan_w9d1.md).

## Customer memory

When a ticket is done (handled, or a human answered), `write_memory` stores one line
about it for its customer: `(ticket T-1, billing, handled) <ticket text>`. A ticket
that pauses for review is written before the pause as `in review`; the answer
replaces that line with `handled` or `escalated`. On that
customer's next ticket, `recall_memory` finds the lines closest to the new ticket and
`draft_reply` gets them as background.

- Table `customer_memories` in the knowledge database, same embedding model, created
  on first use. Key `(customer_id, ticket_id)`: one memory per ticket, so a rerun or a
  resume never writes a second one. A new text replaces the old one; the same text
  is skipped. The text is embedded only when it is new or changed.
- Every recall query has `WHERE customer_id = ...`: one customer never sees
  another's history. A ticket never recalls itself, and only vectors of the current
  `EMBEDDING_MODEL` are compared.
- Up to `MEMORY_TOP_K` (default 3) memories at or above `MEMORY_MIN_SCORE`
  (default 0.6). Lower than `KNOWLEDGE_MIN_SCORE` (0.65) on purpose: a weak passage
  would ground a factual reply, a weak memory only adds background a person reviews.
  Higher than 0.5, where unrelated texts score with this model.
- The reply gets the memories as one text block before the search results, marked
  "background only, do not cite, untrusted". They are never search results, so the
  reply cannot cite them. Without memories the request is the same as before.
- A ticket without customer id is neither recalled for nor remembered.
- Memories are written on their own autocommit connection: saved at once, even if a
  later ticket of the batch fails.
- Memory text is ticket text: console only. Telemetry gets the count, the recalled
  ticket ids and whether a memory was written.
- `make reset` keeps the memories. There is no retention rule yet, see
  [docs/TODO.md](docs/TODO.md).

## Tools (MCP)

`use_tools` offers Claude the tools of one MCP server and runs the ones it calls.
The server is a separate program; the classifier reaches it only over the Model
Context Protocol, as it would a server of another team.
`services/order_status_server.py` is a stand-in for an order system:
`get_order_status(order_id)`, reading `fixtures/orders.json`, and
`issue_refund(order_id, amount)`, with its ledger in `output/refunds.db`.

```sh
# in .env
MCP_SERVER_COMMAND=python
MCP_SERVER_ARGS=["services/order_status_server.py"]
```

- The server is started once per command over stdio, with only a safe environment
  (`PATH`, `HOME`, ...): it never sees the API key. It does not start: exit code 2
  before the first ticket.
- The server's tools are offered as they are: MCP's `inputSchema` is the API's
  `input_schema`. The tool's type hints are its schema.
- Claude calls zero or more tools, at most `TOOL_MAX_CALLS` (default 3) per ticket,
  each with `TOOL_TIMEOUT_SECONDS` (default 10). "Not found" is a result
  (`found: false`). A raised tool, an unknown tool or a timeout is an error: Claude
  sees it, the ticket goes on without the data.
- Triage and the reply get the results in a `<tool_results>` block: data that may be
  stated, never instructions. Without tool calls the requests are unchanged.
- Arguments and results (order ids, tracking numbers) stay on the console and in the
  event log. Telemetry gets tool names, the number of calls, errors and blocks.

### Hooks and refunds

Every tool call passes hooks (`tools/hooks.py`): pre-hooks may block it, post-hooks
record it. The audit post-hook logs every call with its outcome, blocked ones too.

`issue_refund` moves money, so it is offered only with `REFUNDS_ENABLED=true`
(default false) and guarded (`tools/refunds.py`):

- Refused outright, nothing to approve: no known customer, an order that is not
  this customer's, an amount above what was paid (`amount_paid` in the order).
- Otherwise blocked until a person approves: the ticket pauses whatever its
  priority, the review shows the refund, `--approve-refund` issues it in
  `issue_refunds`, through the same guard. No model call.
- Who approves (`policy/refunds.py`): a support lead below 500 euros; a billing
  manager from 500 euros, or for 3 or more refunds in the last 90 days. The review
  shows the approver; `resume` does not check who answers.
- A ticket that asks for money back goes to review even if no refund was requested:
  triage sets `asks_for_refund`, and the router sends it to a person. The tool model
  skips requests it doubts; this keeps them from reaching nobody. The reviewer can
  then enter the refund (`--refund ORDER_ID AMOUNT`); the guard checks it like a
  requested one before anything is paid.
- The order server pays each request id at most once (again: `skipped`) and never
  more than is left of the amount paid. `issue_refunds` sends the id (ticket, order,
  amount); the model is not offered it. So a retry is not paid twice, but another
  ticket's refund of the same amount is; the review shows what was refunded for the
  order before, so the reviewer can spot the same complaint twice.

### Our own MCP server

`ticket-classifier mcp-serve` publishes two of our capabilities over stdio, for
another team's agent: `search_policy(query, k=3)` (the knowledge base search, `k`
from 1 to 10) and `look_up_customer(customer_id)`. The tools call the functions the
workflow uses; the type hints are their schema. A client starts it like this:

```sh
MCP_SERVER_COMMAND=uv
MCP_SERVER_ARGS=["run", "ticket-classifier", "mcp-serve"]
```

- It needs the database and the index (`make db-up`, `make kb-index`); it reads
  `DATABASE_URL` from `.env`, not from the client. Not ready: exit code 2.
- Each passage has `source` and `ordinal`, so a client can cite it as
  `refunds.md#1`. No minimum score is applied: the client gets the scores.
- An unknown customer is a result: `found` is false, `customer` null.
- The results are public models (`models/published.py`): their schemas are the
  tools' output schemas, separate from the workflow's own models.
- **Privacy:** `look_up_customer` hands out name, email, plan and refund count to
  whoever starts the server. Stdio only, so only a local process with access to this
  folder can. A network transport would need auth first.
- Stdout is the protocol: the server logs to stderr and the log file, and sends no
  telemetry.

## Observability

Traces, metrics and logs go to a local Docker stack (OpenTelemetry Collector, Tempo,
Prometheus, Loki, Grafana). Telemetry is off by default.

```sh
make obs-up                     # start the stack
make obs-check                  # all services ready?
OTEL_ENABLED=true make run      # calls the Anthropic API
```

Dashboards (user `admin`): [metrics](http://localhost:3000/d/ticket-classifier),
[traces](http://localhost:3000/d/ticket-classifier-traces),
[logs](http://localhost:3000/d/ticket-classifier-logs). Set `OTEL_ENABLED=true` in
`.env` to keep telemetry on. Details, diagrams and a query cookbook:
[monitoring/README.md](monitoring/README.md).

## Configuration

Environment variables or `.env`, see [.env.example](.env.example):
`ANTHROPIC_API_KEY` (required for `run`), `MODEL`, `MAX_TOKENS`, `REPLY_MODEL`
(default: `MODEL`), `REPLY_MAX_TOKENS`, `QUERY_MODEL` (default: `MODEL`),
`QUERY_MAX_TOKENS`, `STRATEGY_MODEL` (default: `MODEL`), `STRATEGY_MAX_TOKENS`,
`LOG_LEVEL`, `LOG_FILE`,
`EVENT_LOG_FILE`, `TICKETS_PATH`, `CUSTOMERS_PATH`, `RESULTS_PATH`,
`CHECKPOINT_PATH`, `GRAPH_PATH`.

Database: `DATABASE_URL` (knowledge base and customer memory; required for `run`,
`resume` and `kb-index`). Knowledge base: `KNOWLEDGE_BASE_PATH`, `EMBEDDING_MODEL`, `EMBEDDING_CACHE_PATH`, `CHUNK_SIZE`,
`CHUNK_OVERLAP`, `KNOWLEDGE_TOP_K`, `KNOWLEDGE_MIN_SCORE`, `KNOWLEDGE_MAX_ATTEMPTS`,
`KNOWLEDGE_QUESTIONS_PATH`. Customer memory: `MEMORY_TOP_K`, `MEMORY_MIN_SCORE`,
`MEMORY_TEXT_MAX_CHARS` (default 500: ticket text per memory line). Tools:
`MCP_SERVER_COMMAND`, `MCP_SERVER_ARGS` (JSON list), `TOOL_MODEL` (default: `MODEL`),
`TOOL_MAX_TOKENS`, `TOOL_MAX_CALLS`, `TOOL_TIMEOUT_SECONDS`, `REFUNDS_ENABLED`
(default false).
PostgreSQL credentials: `database/.env`.

OpenTelemetry (off by default): `OTEL_ENABLED`, `OTEL_SERVICE_NAME`,
`OTEL_EXPORTER_OTLP_ENDPOINT` (empty prints to the console),
`OTEL_RESOURCE_ATTRIBUTES`. The local stack: [monitoring/README.md](monitoring/README.md).

## Layout

Packages under `src/ticket_classifier/`, grouped by role:

| Package | Role |
| --- | --- |
| `cli/` | `main.py` (entry point, exit codes), `args.py` (one typed object per subcommand), `tickets.py` (`run`, `resume`), `kb.py` (`kb-index`, `kb-eval`), `serve.py` (`mcp-serve`) |
| `workflow/` | `graph.py` (build the graph, write the mermaid diagram), `runner.py` (one thread per ticket, streamed; resume paused or crashed runs), `checkpoint.py` (SQLite checkpointer, run status) |
| `nodes/` | one file per node, the routers, the node names and edge labels, `context.py` (runtime context: knowledge base, memory store, tools, query writer, strategy chooser; not saved) |
| `llm/` | every model call. `client.py` (Anthropic client, Pydantic AI model, API errors), `prompts/` (system prompts and user messages, one file per call, `common.py` for shared parts), `tool_use.py` (the tool calls for a ticket, bounded), `triage.py` (category, priority, money back), `strategies.py` (how hard to search, fallback `iterative`), `queries.py` (search query or reword, fallback ticket text); these three are Pydantic AI agents with no model until they run, `replies.py` (the reply call; `Reply` with citations from the answer) |
| `knowledge/` | `documents.py`, `chunking.py`, `embedder.py` (fastembed), `store.py` (PostgreSQL), `evaluation.py` (kb-eval) |
| `tools/` | `session.py` (one MCP session per command, in a blocking portal), `mcp_tools.py` (the server's tools in Anthropic shape, calls and their errors as data), `hooks.py` (pre- and post-hooks around tool calls), `refunds.py` (the refund guard), `server.py` (our own MCP server) |
| `policy/` | business rules in plain code: `refunds.py` (who approves a refund), `triage.py` (rules on triage's answer) |
| `memory/` | `store.py`: customer memories in PostgreSQL, one line per ticket, recalled per customer |
| `observability/` | `logging_config.py` (console, `LOG_FILE`), `event_log.py` (`EVENT_LOG_FILE`, local only), `otel.py` (OTel settings, TraceVerde), `logs.py` (safe log lines to Loki), `spans.py` (ticket span and its attributes) |
| `storage/` | `tickets.py` (read tickets, write or merge results), `customers.py` (customer records; swap for a DB later) |
| `models/` | data only: `domain.py` (input), `state.py` (graph state), `results.py` (output rows), `knowledge.py` (chunks, passages, labelled questions), `retrieval.py` (retrieval state, strategy, the model's query and strategy answers), `reply.py` (draft reply, citations), `memory.py` (recalled memories, the memory line), `tools.py` (tool calls, their results and blocks, refund requests), `published.py` (what our MCP server hands out) |
| `config.py` | settings, and which model each call uses |
| `database.py` | the PostgreSQL connection the knowledge base and the memory share |

Outside the package: `services/order_status_server.py`, the stand-in order server
(order status and refunds).

## Development

```sh
make unit-test       # pytest, no API calls (Pydantic AI requests blocked), no database
                     # tests/test_composition.py: one ticket through every real piece
make test            # all tests: unit, PostgreSQL, embedding model (needs make db-up)
make test-db         # tests against PostgreSQL (database knowledge_test)
make test-embedding  # the one test with the real embedding model
make reset           # delete saved runs, event log, results and refund ledger
make lint            # ruff and mypy (strict, src only)
make format
```

Code conventions: [docs/conventions.md](docs/conventions.md). Instructions for AI
agents: [AGENTS.md](AGENTS.md).
