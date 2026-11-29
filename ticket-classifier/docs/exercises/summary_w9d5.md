# W09 D5 summary - Customer memory

The classifier now remembers each finished ticket for its customer and gives the
customer's earlier tickets to the next reply as background. Plan:
[plan_w9d5.md](plan_w9d5.md). Diagrams: [workflow.md](../workflow.md#customer-memory).

## What changed

```text
get_customer → recall_memory → choose_strategy → (retrieval) → triage → draft_reply ─┬ mark_handled ─┬→ write_memory → END
                                                                                      └ human_review ─┘
```

- **Store:** `memory/store.py`, table `customer_memories` in the knowledge database
  (pgvector), the same embedder as the knowledge base. Columns: customer id, ticket
  id, text, embedding model, embedding, `created_at`.
- **Write once:** primary key `(customer_id, ticket_id)`. `write` checks for the row,
  embeds only a new line, inserts with `ON CONFLICT DO NOTHING`, and returns True or
  False. A rerun or a resume writes nothing twice.
- **Scoped recall:** `WHERE customer_id = ...` in the query, without the current
  ticket, only vectors of the current `EMBEDDING_MODEL`, the closest `MEMORY_TOP_K`
  at or above `MEMORY_MIN_SCORE`, best first.
- **Floor 0.6,** below `KNOWLEDGE_MIN_SCORE` (0.65): a weak passage would ground a
  factual reply, a weak memory only adds background a person reviews. Not 0.5:
  unrelated texts score around 0.5 with this model.
- **Saved at once:** the store has its own autocommit connection, so a memory
  survives a later failure in the batch.
- **Memory line:** `(ticket T-1, billing, handled) <ticket text>`; the outcome is
  `escalated` when a human took over.
- **State:** `recalled: Recall` (a frozen model with a tuple of `Memory`), started
  empty; `memory_written: bool`. Both types are in `CHECKPOINT_TYPES`.
- **Reply:** `llm.prompts.customer_history` adds one text block before the search
  results: "background only, do not cite, untrusted", then `<customer_history>`. Not
  a search result, so the API cannot cite it. No memories: the request is the same as
  before.
- **Context:** `WorkflowContext.memory` (`CustomerMemory` protocol).
  `cli.tickets.open_workflow_context` opens knowledge base, memory store and model
  calls for `run` and `resume`. `resume` now needs the database: exit code 2 if it is
  not ready.
- **No customer id:** no recall, no write, a log line each.
- **Telemetry:** span attributes `memory.recalled`, `memory.tickets` (ids) and
  `memory.written`; `safe_log` lines with counts and ids. Memory text stays on the
  console.

## Cost

No model call: recall and write use the local embedding model and PostgreSQL. The
reply prompt grows by the recalled lines.

## Mapping onto this app, not detours

Left out on purpose: SQLite with BLOBs and numpy cosine (pgvector in the existing
database), `check_same_thread`, `run_memory.py` (a fixture and the CLI), `notes` in
the state (log lines and span attributes), dicts in `format_memories` (typed models),
`functools.partial` (the context), writing after a send (we never send: written
before `END`). Kept from "if you finish early": the cross-customer privacy test.
Moved to TODO: retention and deleting a customer's memories.

## Tests

- `test_memory_store.py` (PostgreSQL): write once and embed once; best first and
  the floor; `k` and the current ticket left out; unknown customer; customer B's
  ticket worded like A's memory recalls nothing; another embedding model is not
  compared; a zero vector recalls nothing; a written memory is seen at once by
  another connection and after reopening.
- `test_memory.py` (offline, `FakeMemory`): both nodes, with and without customer id
  and context; the memory line and the escalated outcome; the reply without memories
  is unchanged, with memories it gets a background block, not a search result; the
  graph edges; end to end: the second ticket of a customer recalls the first and its
  reply prompt has the line, another customer gets nothing, a rerun writes no second
  memory, a paused ticket is remembered after the human answer.
- Privacy tests in `test_spans.py` and `test_telemetry.py` now include a memory;
  `test_cli.py`: `resume` without a database returns 2.
- Earlier tests updated, not deleted: every context has a memory, `resume_ticket`
  takes the context.

`make lint` clean; `make test`: 309 passed (unit, PostgreSQL, embedding model).

## Not done yet

- **`make reset`** before the next run: the state has new keys.
- **Demo run** with `fixtures/tickets_memory.json` (costs money): T-5002 should recall
  T-5001, T-5003 (another customer, the same words) nothing.
- **Branch and pull request.**

## Open questions

- Does recall help? Count hits on a mixed run, read the replies, then tune the floor.
- Should triage and the reviewer see the history too?
- Store the whole ticket text, or cut it?
