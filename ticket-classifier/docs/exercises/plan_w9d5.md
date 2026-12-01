# W09 D5 - Customer memory plan

When a ticket is done, remember one short line about it for its customer. On that
customer's next ticket, recall the relevant lines and give them to the reply as
background, never as a source. Source: `week-09/day-5/exercise/exercises.md`, mapped
onto this app. Builds on `plan_w9d4.md`.

```text
get_customer → recall_memory → choose_strategy → (retrieval) → triage → draft_reply ─┬ mark_handled ─┬→ write_memory → END
                                                                                      └ human_review ─┘
```

## Decisions

| Topic | Choice | Why |
| --- | --- | --- |
| Store | Table `customer_memories` in the PostgreSQL knowledge database, pgvector | We already run pgvector; the exercise's SQLite BLOBs and numpy cosine exist only because its baseline has no database |
| Embedder | `knowledge.embedder` (fastembed), the same model as the knowledge base | The exercise's "reuse Day 1's parts"; one model download |
| Key | Primary key `(customer_id, ticket_id)` | Idempotent write: `INSERT … ON CONFLICT DO NOTHING`, safe against two runs at once |
| Embed once | Check for the row first, embed only if missing | The exercise's "embed on write, not on recall" |
| Scope | `WHERE customer_id = %s` in every recall query | That clause is the privacy boundary; tested like one |
| Own ticket | Recall excludes the current `ticket_id` | A rerun must not recall itself |
| Model column | `embedding_model` per row; recall only rows of the current model | A model change must not compare vectors of different models |
| Floor | Setting `MEMORY_MIN_SCORE`, default 0.6, below `KNOWLEDGE_MIN_SCORE` (0.65) | A weak passage grounds a factual reply, so its floor is high; a weak memory only adds background a person reviews, so its floor is low |
| Top k | Setting `MEMORY_TOP_K`, default 3 | Like `KNOWLEDGE_TOP_K` |
| State | `recalled: Recall`, a frozen model holding `memories: tuple[Memory, ...]` | Immutable state; a tuple directly in the state would load back as a list |
| Write position | After `mark_handled` and `human_review`, before `END` | We draft and never send; a ticket is done when it is handled or a human answered |
| Resume | `resume` gets a context with the memory store | Today resume runs without context; `write_memory` runs after `human_review` and needs it |
| No customer id | Skip recall and write, with a log line | No key to scope by |
| Reply prompt | A `<customer_history>` text block before the search results, with "background, do not cite" inside the block | No citations from it; an empty recall leaves the request byte for byte as today, so the rule cannot sit in the system prompt |
| Memory line | `(ticket T-1001, billing, handled) <ticket text>` | Ticket, category and outcome, as the exercise asks |
| Privacy | Memory text is ticket text: console only. Spans and Loki get counts and `memory.written` | Same rule as queries and replies |

## Part 1: The memory store

1. [x] Models `Memory` (customer id, ticket id, text, score) and `Recall`; settings
   `MEMORY_MIN_SCORE` and `MEMORY_TOP_K` in `config.py` and `.env.example`.
2. [x] `memory/` package: `MemoryStore` with `write(customer_id, ticket_id, text) ->
   bool` and `recall(customer_id, ticket_id, query) -> tuple[Memory, ...]`. The table
   in its own SQL, created like the knowledge tables. Exports in `__init__.py`.
3. [x] `format_memories(memories)`: one line per memory, tagged with the ticket, with
   no citation label. It must not look like `policies_block`.
4. [x] Store tests against `knowledge_test` (`postgres` marker, `KeywordEmbedder` from
   `tests/helpers.py`):
   - write returns True, then False for the same ticket;
   - recall returns only the given customer's rows, best first, without the
     sub-floor one and without the current ticket;
   - an unknown customer recalls nothing;
   - customer B, with a ticket worded almost like A's, recalls nothing of A's;
   - rows survive a new connection.

## Part 2: Two nodes and the reply

5. [x] `TriageUpdate.recalled: Recall`, started empty in `initial_state`; `Recall` and
   `Memory` in `CHECKPOINT_TYPES`. Needs `make reset` (ask first).
6. [x] `WorkflowContext.memory`, a `MemoryStore` protocol; `commands.run` and
   `commands.resume` open it. Remove the "no context" path in `resume_ticket`.
7. [x] Node `recall_memory` after `get_customer`: recalls for the ticket text, writes
   `recalled`, `safe_log` with the count.
8. [x] Node `write_memory` after `mark_handled` and `human_review`: composes the line,
   calls `write`, logs "written" or "already there". The back-edge stays the only
   cycle.
9. [x] `reply_content` gets the memories: the history block only when there are
   some. Test that an empty recall gives exactly today's content.
10. [x] Span attributes `memory.recalled` (count) and `memory.written`; monitoring
    README.
11. [x] Demo: `fixtures/tickets_memory.json`, two related tickets from one customer and
    a similar one from another. Run it twice: the second run recalls across processes.
    **Costs money: ask first.**
12. [x] Tests, offline, with a `FakeMemory` in the fixture (fresh per test):
    - `recall_memory` records what the store returns; no customer id, no recall;
    - `write_memory` writes once, then reports "already there";
    - end to end: the first ticket's line reaches the second ticket's reply prompt;
      another customer's ticket gets no history block;
    - a resumed ticket writes its memory.
    Fix the earlier tests the new node order breaks; update them, don't delete them.
13. [x] `make lint`, `make format`, `make test` (the store touches SQL). README (graph,
    settings, layout), `conventions.md` if a rule is new.
14. [ ] Branch and pull request. **Ask first.**

## Changes during implementation

- **Floor 0.6, not 0.5.** With `bge-small-en-v1.5` unrelated texts score around 0.5,
  so 0.5 would let almost every memory through. 0.6 is still below the knowledge
  floor.
- **Own autocommit connection** for the store (`open_memory_store`): a memory is saved
  when it is written, even if a later ticket of the batch fails. The knowledge
  connection commits only at the end. Tests pass the rolled-back test connection.
- **`format_memories` is `llm.prompts.customer_history`:** every prompt lives in
  `llm/`. It also says the history is untrusted user input, like the ticket.
- **`Memory` has no customer id:** recall is scoped by its query, the model does not
  need it.
- **`memory_written` in the state**, so the span gets `memory.written`; spans also get
  `memory.tickets` (ids only).
- **`resume` opens the whole context** (knowledge base, memory, model calls) with
  `cli.tickets.open_workflow_context`, the same as `run`; it returns exit code 2 if
  the database is not ready.

## Expected outcome

- [x] `MemoryStore` reuses the knowledge base's embedder and database; no new vector
      code.
- [x] `write` is idempotent on the ticket (True, then False) and embeds once.
- [x] `recall` is scoped to the customer, best first, without sub-floor matches.
- [x] `MEMORY_MIN_SCORE` is below `KNOWLEDGE_MIN_SCORE`, and the plan says why.
- [x] `format_memories` names the ticket and carries no citation label.
- [x] The state has `recalled`, started empty.
- [x] `recall_memory` runs right after `get_customer`, `write_memory` right before
      `END`; both get the store through the context.
- [x] The reply gets the memories as a separate block; an empty recall changes
      nothing.
- [x] Exactly one cycle: `critique_retrieval → formulate_query`.
- [ ] The demo shows continuity (same customer) and scope (other customer).
- [x] Offline tests plus store tests; earlier tests updated, not deleted.
- [ ] Work on a branch with an open pull request.

## Detours: exercise parts that should not stay

| Exercise part | Here instead | Why |
| --- | --- | --- |
| SQLite `memory.db`, `_to_blob`/`_from_blob`, numpy `cosine_scores` | pgvector in the existing database | Vector search in SQL; no second vector store to keep in sync |
| `check_same_thread=False` | Not needed | A PostgreSQL connection |
| `run_memory.py` script | A fixture file and the CLI | One way to run tickets |
| `notes` in the state | Log lines and span attributes | As in W9D4 |
| `format_memories` accepts dicts | Typed `Memory` models | The state holds models |
| `functools.partial` for the store | `WorkflowContext` | Our injection pattern |
| Write after `send_reply` | Before `END` | We never send; a person does |
| "If you finish early": one store abstraction for knowledge and memory | Later, once both exist | Two concrete stores first, then see what they share |
| "If you finish early": model summaries instead of the ticket text | Later | A summary can be wrong in a way the text cannot |

Not a detour, though the exercise lists it under "if you finish early":

- **The privacy test** (customer B recalls nothing of A's): step 4 has it.
- **Forgetting.** Memories are ticket text, kept forever, so personal data without an
  end. Long term this needs a retention rule (e.g. `MEMORY_RETENTION_DAYS` and a
  delete command) and a way to delete one customer's memories on request. On
  `docs/TODO.md`, not in today's scope.

## Open questions

- Should triage see the history too? A third message about the same late refund
  might deserve a higher priority. The exercise feeds only the reply.
- Store the whole ticket text or cut it to N characters?
- Does recall help? Count over a mixed run how often it finds something, and read
  those replies.

## Docs

- [pgvector](https://github.com/pgvector/pgvector)
- [PostgreSQL INSERT … ON CONFLICT](https://www.postgresql.org/docs/current/sql-insert.html)
- [LangGraph runtime context](https://docs.langchain.com/oss/python/langgraph/graph-api)
