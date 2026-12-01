# W10 D1 summary - Tools over MCP

The classifier can now use tools it did not write: a separate MCP server publishes
`get_order_status`, Claude calls it for a ticket, and triage and the reply get the
result. Plan: [plan_w10d1.md](plan_w10d1.md). Diagrams:
[workflow.md](../workflow.md#tools-over-mcp).

## What changed

```text
get_customer → recall_memory → use_tools → choose_strategy → (retrieval) → triage → draft_reply → …
                                   │
                                   └ no MCP_SERVER_COMMAND: no tools, no model call
```

- **Server:** `services/order_status_server.py`, outside the package: `FastMCP`, one
  typed tool `get_order_status(order_id: str)`, data in `fixtures/orders.json`. An
  unknown id returns `{"found": false, ...}`. The type hints are the schema.
- **Client:** `tools/mcp_tools.py` and `tools/session.py`. `McpTools` reads the tool list once and offers
  it in Anthropic shape (`inputSchema` → `input_schema`, a rename). `call` returns a
  `ToolCall` with a result or an error, never raises: unknown tool, raised tool,
  invalid arguments and timeout are all errors as data.
- **One session per command:** the async MCP client runs in an AnyIO blocking portal
  (an event loop in a thread); sync code calls into it. The stdio server starts once,
  with only the SDK's safe environment: no API key. `stdio_connect` for real runs,
  a connection to an in-memory server in the tests.
- **Startup checked:** a server that does not start raises
  `ToolServerUnavailableError`; `run` and `resume` stop with exit code 2 before the
  first ticket.
- **Tool step:** `llm/tool_use.py` runs the tool-use loop: the model's `tool_use`
  blocks go to the server, the results back as `tool_result` (`is_error` for
  errors), until it is done, refuses, or `TOOL_MAX_CALLS` (default 3) calls are made.
  The prompt gets the ticket and the customer id, not the customer record.
- **Node:** `use_tools` after `recall_memory`, so triage and the reply get the data
  whatever the strategy. The reword is still the only cycle.
- **Prompts:** triage and reply get a `<tool_results>` block: data that may be
  stated, never instructions; an error means the data is unknown. No tool calls: the
  requests are unchanged.
- **State:** `tool_use: ToolUse` (frozen, a tuple of `ToolCall`), started empty; both
  in `CHECKPOINT_TYPES`.
- **Settings:** `MCP_SERVER_COMMAND`, `MCP_SERVER_ARGS` (JSON list), `TOOL_MODEL`,
  `TOOL_MAX_TOKENS` (500), `TOOL_MAX_CALLS` (3), `TOOL_TIMEOUT_SECONDS` (10).
- **Telemetry:** span attributes `tools.calls`, `tools.names`, `tools.errors`; a
  `safe_log` line with names and counts. Arguments and results stay on the console.
  The `mcp` loggers are set to WARNING.
- **Dependency:** `mcp>=1.29,<2` (1.30 installed), without the `[cli]` extra.

## Cost

Without a server: nothing changes. With a server: one more model call per ticket,
plus one per round of tool calls (a ticket that looks up one order: two calls).

## Mapping onto this app, not detours

Our app has no agent loop, so the exercise's dispatch branch in
`_execute_client_tool` and `ALL_TOOLS` became a node with its own bounded tool-use
call. Left out on purpose: `run_mcp.py` (a fixture and the CLI), the loop's
system-prompt nudge (it lives in the tool-use prompt), `asyncio.run` per operation
(one session per command), `mock_orders.json` next to the code (`fixtures/`), the
`[cli]` extra and the Inspector, "two clients, one server", and `list_recent_orders`
for now. Kept from "if you finish early": a failing server comes back as an error,
and the session is pooled.

## Tests

- `test_mcp_tools.py`, against a `FastMCP` server in the test, no subprocess: the
  schema in Anthropic shape; a result; not-found is data; a non-object result is
  wrapped; a raising tool, invalid arguments, an unknown tool and a timeout are
  errors, and the session survives the timeout; a server that does not start is named;
  a caller's own error passes through unwrapped; no command means no tools.
- `test_tool_use.py`, with a scripted model and `FakeTools`: no tools, no call; one
  tool turn then done, with the result matched to its `tool_use` id; an error sent
  back as `is_error`; the bound stops a model that keeps calling; a refusal keeps what
  was found; `TOOL_MODEL`; the prompt has the customer id but not the record; the
  node with and without tools; prompts unchanged without tool calls, with a
  `<tool_results>` block with them; the graph edges; end to end, the result reaches
  triage and reply, and a failing tool does not fail the ticket.
- Privacy tests in `test_spans.py` and `test_telemetry.py` now include a tool call;
  `test_spans.py` checks the tool attributes; `test_cli.py` checks exit code 2 for a
  server that does not start.
- Earlier tests unchanged in what they check: the `tools` fixture offers no tools, so
  they see no extra call.
- By hand, no API call: the real server over stdio lists its tool, finds `ORD-1042`,
  returns `found: false` for an unknown id, and a missing script raises
  `ToolServerUnavailableError`.

`make lint` clean; `make test`: 336 passed (unit, PostgreSQL, embedding model).

## Not done yet

- **`make reset`** before the next run: the state has a new key.
- **Demo run** with `fixtures/tickets_orders.json` and the server in `.env` (costs
  money): T-6001 should get "in transit with DHL", T-6002 "we cannot find this
  order", T-6003 no tool call.
- **Branch and pull request.**

## Open questions

- Cite tool results like policies?
- Several servers: tool name prefixes.
- One call for strategy and tools instead of two?
- Finding orders without an id, and who may see the customer id.
