# W10 D2 summary - Our own MCP server

The classifier now publishes two of its capabilities over MCP, for another team's
agent: policy search and customer lookup. Plan: [plan_w10d2.md](plan_w10d2.md).
Diagram: [workflow.md](../workflow.md#our-own-server).

## What changed

```text
another team's agent ──MCP (stdio)──▶ ticket-classifier mcp-serve
                                        ├ search_policy    → KnowledgeBase.search
                                        └ look_up_customer → get_customer
```

- **Server:** `tools/server.py`, `build_server(knowledge, customers=get_customer)`
  returns a `FastMCP("ticket-classifier")` with two typed tools. No hand-written
  schema.
- **`search_policy(query, k=3)`:** `k` from 1 to 10 (`Annotated` with `Field`), so a
  client cannot pull the whole index. Returns `{"passages": [...]}`, each with
  source, ordinal, text, score. No minimum score: the client decides.
- **`look_up_customer(customer_id)`:** calls `get_customer`; returns `found`,
  `customer_id` and the `customer` record (null when not found).
- **Public models** in `models/published.py` (`PolicySearchResult`,
  `PolicyPassage`, `CustomerLookup`): the tools' output schemas. The workflow's own
  models can change without changing what clients see.
- **`cli/main.py`:** one `exit_code` maps missing setup (database, model, index,
  API key, MCP server) to exit code 2 for every command; the handlers only do
  their work. Each command gets its root span in one place.
- **Command:** `ticket-classifier mcp-serve` opens the knowledge base with autocommit,
  checks the index, then serves on stdio until the client closes. Not ready: exit
  code 2. No telemetry; logs go to stderr, as stdout is the protocol.
- **`open_knowledge_base`** takes `autocommit` for a long-running process.
- **Version** 0.2.0.

## Mapping onto this app, not detours

The root launcher became a CLI subcommand; `run_mcp_server.py` became a by-hand check
with our D1 client. Left out on purpose: a lazy global knowledge base, the
`[cli]` extra and the Inspector, the classifier calling its own server,
`recent_tickets` over memories (privacy, TODO #19), and "two servers, one client"
(TODO #11). Kept from "if you finish early": `source` and `ordinal` in each passage,
so a client can cite it.

## Tests

- `test_mcp_server.py`, over the in-memory transport with a fake knowledge base:
  both tools listed; schemas from the hints (`query` and `customer_id` required, `k`
  an integer, default 3, bounds 1 and 10); search returns the passages and passes
  `k` on, default 3; `k` of 0 or 11 is an error and no search; a known and an unknown
  customer; served equals `get_customer` for every fixture customer; the output
  schemas are the public models, without the internal notes; `mcp-serve`
  without a database exits with 2.
- By hand, over stdio: our D1 client started `uv run ticket-classifier mcp-serve`,
  listed both tools, got three refund passages for "how long until my refund
  arrives?", customer 1001, and `found: false` for an unknown id.

`make lint` clean; `make test`: 357 passed.

## Not done yet

- Branch and pull request.

## Open questions

- Should `look_up_customer` hand out the whole record, or a narrower tool only the
  plan?
- Should `search_policy` apply `KNOWLEDGE_MIN_SCORE` by default (TODO #6)?
- A network transport needs auth first.
