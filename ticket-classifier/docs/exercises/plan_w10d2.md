# W10 D2 - MCP server plan

Publish two of the classifier's own capabilities over MCP, so another team's agent can
use them: policy search and customer lookup. D1 made us a client; today we are the
server. Source: `week-10/day-2/exercise/exercises.md`, mapped onto this app.

```text
another team's agent ──MCP (stdio)──▶ ticket-classifier mcp-serve
                                        ├ search_policy    → KnowledgeBase.search
                                        └ look_up_customer → storage.get_customer
```

The workflow does not change: it keeps calling the knowledge base and customers in
process. The server is a second door to the same functions.

## Decisions

| Topic | Choice | Why |
| --- | --- | --- |
| Where the logic lives | `tools/server.py`: `build_server(knowledge, customers=get_customer) -> FastMCP("ticket-classifier")` | Importable and testable, as the exercise asks. Next to the client in `tools/` |
| How it starts | CLI subcommand `ticket-classifier mcp-serve` (stdio), not a launcher file at the root | One way to run things: the CLI. `services/` is for other teams' stand-ins, not our own code |
| Injection | `knowledge` is a `KnowledgeSearch` (the protocol in `nodes/context.py`); `customers` a function `str -> Customer \| None` | Tests pass a stub: no model, no database, no network |
| Real knowledge base | Opened once when the server starts (FastMCP `lifespan`), closed when it stops; not a lazy global | One connection for the life of the process, no global state. Check `lifespan` in the SDK docs for the pinned version first; fallback: open on the first call |
| `search_policy` | `search_policy(query: str, k: int = 3) -> list[PolicyHit]`; `k` bounded 1 to 10 with `Annotated[int, Field(ge=1, le=10)]`. `PolicyHit`: `source`, `ordinal`, `text`, `score` | The type hints are the schema. `source#ordinal` is the id our replies cite, so a client can cite it too (the exercise's "richer results"). Bounded `k`, so a client cannot pull the whole index |
| Minimum score | Not applied: the client gets the scores and decides | `KNOWLEDGE_MIN_SCORE` is the workflow's rule, not the data's |
| `look_up_customer` | Calls `get_customer`; unknown id: `{"found": false, "customer_id": ...}`; known: `found: true` plus the `Customer` fields | Publishes the function, does not rewrite it. Not-found is data, as in `order_status_server.py` |
| Privacy | Stdio only, no network transport. The README says the server hands out name, email and refund history to whoever starts it | A local process has the same rights as the CLI. A network server would need auth first |
| Stdout | The server logs to stderr and the log file only; no OTel in the server process | Stdout is the protocol channel: one stray print breaks it |
| Environment | The server reads `DATABASE_URL` from `.env` like the CLI | The D1 client passes only the SDK's safe environment, so a client cannot hand it the password |
| Version | `pyproject.toml` 0.1.0 → 0.2.0; `build_server` exported from `tools/__init__.py` | The exercise's habit |

## Part 1: The server

1. [x] Read the MCP SDK docs for the pinned version (1.30): `FastMCP` tool schemas from
   `Annotated` and Pydantic return types, `lifespan`, structured output of a list
   (the `"result"` wrapper the exercise warns about).
2. [x] Model `PolicyHit` in `models/knowledge.py`, built from `KnowledgePassage`.
3. [x] `tools/server.py`: `build_server(knowledge, customers)` with `search_policy` and
   `look_up_customer`. No hand-written schema.
4. [x] `mcp-serve` subcommand in `cli/`: loads settings, opens the knowledge base in
   the server's lifespan, runs stdio. Logging to stderr and the file, no OTel.
5. [x] ~~`make mcp-serve` target~~ (see below). README: settings, privacy note, how a client starts it
   (`MCP_SERVER_COMMAND=uv`, `MCP_SERVER_ARGS='["run", "ticket-classifier", "mcp-serve"]'`).

## Part 2: Tests

6. [x] `tests/test_mcp_server.py`, offline: `build_server(StubKnowledge(...), stub
   customers)` through our D1 `in_memory_connect` and `open_session`. Assert:
   - both tools are listed;
   - the schemas come from the hints: `query` and `customer_id` required, `k` an
     integer with default 3, bounded 1 to 10;
   - `search_policy` returns the stub's passages with source, ordinal and score, and
     passes `k` on;
   - `k=50` is an error, not a call to the knowledge base;
   - `look_up_customer` returns a known record and `found: false` for an unknown id.
7. [x] "Written once": the served `look_up_customer` equals `get_customer` for the same
   id (dumped), with the real fixture file.
8. [x] ~~One stdio test (marked `db`, needs `make db-up`)~~ by hand (see below): our D1 client starts
   `ticket-classifier mcp-serve`, lists both tools and gets passages for "how long
   until my refund arrives?". This replaces the exercise's `run_mcp_server.py`.
9. [x] `make lint`, `make format`, `make test`. README (layout, commands, privacy),
   `docs/workflow.md` (a short diagram of the server), summary `summary_w10d2.md`.
10. [ ] Branch and pull request. **Ask first.**

## Changes during implementation

- **Public models in `models/published.py`:** `PolicySearchResult` (a list of
  `PolicyPassage`, built from `KnowledgePassage`) and `CustomerLookup` (`found`,
  `customer_id`, `customer`). They are the tools' output schemas, so the workflow's
  own models and their notes stay private. A model instead of a bare list: no
  `"result"` wrapper.
- **No lifespan:** `mcp-serve` opens the knowledge base around `server.run()`, with
  autocommit (`open_knowledge_base(..., autocommit=True)`): a server holds no
  transaction open for hours, and one failed query does not break the next ones.
  The index is checked before the first request.
- **`PolicySearch` protocol in `tools/server.py`:** `nodes/` has `KnowledgeSearch`,
  but `tools/` must not import `nodes/`.
- **No `make mcp-serve`:** a stdio server waits for a client on stdin; started by
  hand it does nothing useful. The README shows the client settings instead.
- **The stdio proof is by hand, not a test:** a test would need the real embedding
  model and a committed index in the test database. Checked once: our D1 client
  started `uv run ticket-classifier mcp-serve`, listed both tools, got
  `refunds.md#0`, `#1`, `#2` for "how long until my refund arrives?", a customer, and
  `found: false` for an unknown id.
- **`in_memory_connect`** moved from `test_mcp_tools.py` to `tests/helpers.py`, so both
  test files use it.
- **No telemetry in `mcp-serve`:** `main` skips `configure_telemetry`; the server
  makes no model call.

## Expected outcome

- [x] A `FastMCP` server publishes `search_policy` and `look_up_customer`; both
      schemas come from type hints.
- [x] `build_server` takes the knowledge base and the customer lookup as arguments.
- [x] Both tools call the existing functions; nothing is rewritten.
- [x] `ticket-classifier mcp-serve` runs it over stdio; the logic lives in the package.
- [x] Our D1 client calls both tools over stdio, importing no tool code.
- [x] Offline tests over the in-memory transport with a stub knowledge base,
      including served equals native.
- [x] Earlier tests still pass; the workflow is unchanged.
- [ ] Work on a branch with an open pull request.

## Detours: exercise parts that should not stay

| Exercise part | Here instead | Why |
| --- | --- | --- |
| `scoutbot_mcp_server.py` launcher at the project root | `ticket-classifier mcp-serve` | One entry point, the CLI |
| `run_mcp_server.py` demo script | A stdio test and the README command | One way to run things; a test keeps the proof |
| Lazy process-wide knowledge base (module global) | Opened in the server's lifespan | No global state; the connection closes cleanly |
| `mcp[cli]` and the Inspector (`mcp dev`) | Plain `mcp`; Inspector only by hand | A debugging tool, not part of the app |
| "If you finish early": the classifier consumes its own server | Not built | The workflow already has both functions in process; a hop through MCP adds a process and changes nothing. It also clashes with the order server: one server per client today (TODO #11) |
| "If you finish early": `recent_tickets(customer_id)` over the memory store | Not built | Hands out ticket text of a customer to any client; needs the retention and access decisions of TODO #19 first |
| "If you finish early": two servers, one client | Not built | Shows the protocol; for the app it is TODO #11 |

Not a detour, though listed under "if you finish early":

- **Richer results:** `source` and `ordinal`, so a client can cite a passage.

## Open questions

- Should `look_up_customer` hand out the whole record (name, email, refund count)?
  A client that only needs the plan would get less with a narrower tool.
- Should `search_policy` apply `KNOWLEDGE_MIN_SCORE` by default, so clients do not
  ground answers on weak passages (TODO #6)?
- A network transport (streamable HTTP) needs auth; out of scope until a real client
  asks.

## Docs

- [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)
- [Model Context Protocol: tools](https://modelcontextprotocol.io/specification/latest/server/tools)
