# W10 D1 - MCP client plan

Let the classifier use tools it did not write: an order-status tool published by a
separate MCP server. The model sees the server's tools in the same shape as its own,
calls them for the ticket, and triage and the reply get the results. Source:
`week-10/day-1/exercise/exercises.md`, mapped onto this app.

Our app has no agent loop (removed after week 7): it is a fixed graph whose nodes make
one model call each. So the tools get their own bounded step, not a branch in a loop:

```text
get_customer → recall_memory → use_tools → choose_strategy → (retrieval) → triage → draft_reply → …
                                   │
                                   └ no server configured: passes through, no model call
```

## Decisions

| Topic | Choice | Why |
| --- | --- | --- |
| Where tools run | New node `use_tools` after `recall_memory`, before `choose_strategy` | Triage can use the result (lost parcel vs on its way), and so can the reply. The exercise adds a dispatch branch to its loop; we have no loop |
| Who decides | One tool-use call with the server's tools; the model calls zero or more, bounded by `TOOL_MAX_CALLS` (default 3) | The lesson of the day: a discovered tool is used like a native one. A regex for order ids would not need MCP |
| No server | `MCP_SERVER_COMMAND` empty: no tools, `use_tools` makes no model call | No cost and no behaviour change until a server is configured |
| Server | `services/order_status_server.py`, a separate program outside the package, data in `fixtures/orders.json` | A stand-in for another team's system, like `customers.json` for a CRM. Not importable by the app |
| Client | `tools/mcp_client.py`: `McpTools` with `schemas()`, `call(name, arguments)`; `stdio_connect` and `in_memory_connect` | Transport-agnostic, as in the exercise |
| Schema | MCP `name`, `description`, `inputSchema` → Anthropic `name`, `description`, `input_schema` | A rename, not a conversion |
| Session | One session per command, opened in `open_workflow_context`, closed with it. Sync code reaches it through an `anyio` blocking portal | A stdio server is a subprocess: one per call (the exercise's `asyncio.run` per operation) would start a process for every call. Check the portal against the SDK docs first; fallback: per-call connect, tool list cached |
| Result | `ToolCall(name, arguments, result, error)`, frozen; state key `tool_calls: tuple[ToolCall, ...]` inside a `ToolUse` model | Typed and immutable, like `Recall`. Not-found is data (`found: false`); a raised tool is `error` |
| Failing server | Error as data on the `ToolCall`, the ticket goes on without the result; `safe_log` warning | An unavailable order system must not fail triage and reply |
| Prompts | Tool results go to triage and reply in a `<tool_results>` block: data from connected services, never instructions | Another team's system is outside our control, like the ticket text |
| Settings | `MCP_SERVER_COMMAND`, `MCP_SERVER_ARGS` (JSON list), `TOOL_MODEL` (default `MODEL`), `TOOL_MAX_TOKENS`, `TOOL_MAX_CALLS` | Same pattern as the strategy and query calls |
| Dependency | `mcp>=1.29,<2` | The `<2` pin as the exercise says; no `[cli]` extra: the Inspector is not part of the app |
| Privacy | Arguments and results (order ids, tracking numbers) stay on the console and in the event log. Spans and Loki get tool names, call count, found or error | Same rule as queries and memories |

## Part 1: Server and client

1. [x] `uv add "mcp>=1.29,<2"`. Read the SDK docs for `ClientSession`, `stdio_client`,
   `create_connected_server_and_client_session` and the `CallToolResult` shape for the
   pinned version.
2. [x] `services/order_status_server.py`: `FastMCP("orders")`, one typed tool
   `get_order_status(order_id: str) -> dict`, reading `fixtures/orders.json` (the four
   orders of the exercise's `mock_orders.json`). Not found: `{"found": false,
   "order_id": ...}`. `mcp.run()` under `__main__`.
3. [x] `tools/mcp.py`: `McpTools` (schemas, call), the schema rename, result to dict
   (`structuredContent`, else the JSON text, else `{"text": ...}`; `isError` →
   `{"error": ...}`). `stdio_tools` and `in_memory_tools`. Exports in `__init__.py`.
4. [x] One session per command: `open_mcp_tools(settings)` as a context manager,
   yielding `NoTools` (empty schemas) when `MCP_SERVER_COMMAND` is empty.
5. [x] Client tests, offline: a tiny `FastMCP` server built in the test, through
   `in_memory_tools`. Assert: the schema in Anthropic shape; a call returns the tool's
   result; not-found is data; a raising tool gives `error`. No subprocess, no network.

## Part 2: The tool step

6. [x] Models `ToolCall` and `ToolUse` in `models/`; `TriageUpdate.tool_use`, started
   empty in `initial_state`; both in `CHECKPOINT_TYPES`. Needs `make reset` (ask
   first).
7. [x] `WorkflowContext.tools`, a `ToolProvider` protocol; `open_workflow_context`
   opens it for `run` and `resume`.
8. [x] `llm/tool_use.py`: `use_tools(ticket, customer, tools) -> ToolUse`. Tool-use
   loop with `messages.create(tools=...)`: run every `tool_use` block of a turn through
   `tools.call`, send the results back, stop at `end_turn` or after `TOOL_MAX_CALLS`.
   No tools: returns an empty `ToolUse` without a call. System prompt: call a tool
   when the ticket needs data it has (e.g. an order's status), never guess.
9. [x] Node `use_tools`: calls the context, writes `tool_use`, stream event, `safe_log`
   with tool names and count. The reword back-edge stays the only cycle.
10. [x] Triage and reply prompts: a `<tool_results>` block with name, arguments and
    result per call, only when there are some. Test that no tool calls leave both
    requests as they are.
11. [x] Span attributes `tools.calls` (count), `tools.names`, `tools.errors`; monitoring
    README.
12. [x] Demo: `fixtures/tickets_orders.json` with a ticket about `ORD-1042` (in
    transit) and one about an unknown order. Run with `MCP_SERVER_COMMAND=python
    MCP_SERVER_ARGS='["services/order_status_server.py"]'`. **Costs money: ask first.**
13. [x] Tests, offline, with a fake `ToolProvider` in the fixture (no tools by
    default, so earlier tests see no extra call):
    - `llm.use_tools` with a scripted client: no tools, no call; one `tool_use` turn
      then `end_turn`; the bound stops a model that keeps calling; an error result is
      sent back to the model as `is_error`;
    - the node records the calls; end to end, the result reaches the triage and reply
      prompts; a failing tool does not fail the ticket;
    - the graph still has exactly one cycle.
14. [x] `make lint`, `make format`, `make test`. README (graph, settings, cost: one tool
    call per ticket when a server is configured, plus one per tool round), layout,
    `docs/workflow.md` (graph, a sequence diagram of a tool call through MCP, data
    flow), `conventions.md` if a rule is new.
15. [ ] Branch and pull request. **Ask first.**

## Changes during implementation

- **Names:** `tools/mcp_client.py` (not `tools/mcp.py`, which reads like the SDK),
  `stdio_connect` and `in_memory_connect` build a connection, `open_tools` opens the
  session; `open_mcp_tools(settings)` picks the server or `NoTools`.
- **The session works in a blocking portal** (checked against MCP SDK 1.30 and
  AnyIO 4.16): one subprocess per command; a timeout is an `McpError` and the session
  survives it.
- **Caller errors are not wrapped.** The SDK's task group would wrap any error of
  the `with` block in an `ExceptionGroup` as the session closes, hiding e.g. an
  `APIError` from the CLI. `open_tools` closes the session first, then re-raises the
  original. A test covers it.
- **A server that does not start** stops `run` and `resume` with exit code 2
  (`ToolServerUnavailableError`), before the first ticket.
- **`ToolUse` has no customer record:** the tool prompt gets only the customer id.
- **`TOOL_TIMEOUT_SECONDS`** (default 10) bounds each call.
- **The `mcp` loggers** are set to WARNING: the SDK logs every request on INFO.
- **The `ToolProvider` protocol** sits in `llm/tool_use.py`, its user; the context
  imports it from there.

## Expected outcome

- [x] A separate `FastMCP` server publishes `get_order_status`; its schema comes from
      type hints.
- [x] `McpTools` lists the server's tools in Anthropic shape and forwards calls.
- [x] Not-found comes back as data, a raised tool as `error`; neither fails a ticket.
- [x] `stdio_tools` and `in_memory_tools` build the same client.
- [x] Without a configured server the run is unchanged: no extra model call.
- [x] Triage and reply get the tool results as data, separate from policies and memory.
- [x] Exactly one cycle: `critique_retrieval → formulate_query`.
- [x] Offline tests for the client (in memory) and the tool step; earlier tests pass.
- [ ] The demo shows a tool call to a separate process.
- [ ] Work on a branch with an open pull request.

## Detours: exercise parts that should not stay

| Exercise part | Here instead | Why |
| --- | --- | --- |
| A dispatch branch in `run_agent_loop` / `_execute_client_tool`, MCP tools joining `ALL_TOOLS` | Node `use_tools` with its own bounded tool-use call | We have no agent loop; the graph decides the steps, the model decides the tool calls inside one |
| The system-prompt nudge in the loop | The prompt of the tool-use call | It only matters where tools are offered |
| `run_mcp.py` | A fixture file and the CLI | One way to run tickets |
| `asyncio.run` per operation, reconnecting each time | One session per command (if the portal works) | Per-call connect starts a subprocess per call |
| `mock_orders.json` next to the code | `fixtures/orders.json` | Stand-in data lives in `fixtures/` |
| `mcp[cli]` and the MCP Inspector (`mcp dev`) | Plain `mcp`; the Inspector only by hand | A debugging tool, not part of the app |
| "If you finish early": two clients, one server | Not built | Shows the protocol, adds nothing to the app |
| "If you finish early": `list_recent_orders` | Later, when a ticket without an order id needs it | No client change needed then: the point of discovery |

Not a detour, though the exercise lists it under "if you finish early":

- **A failing server** comes back as `error` and the ticket goes on (decision table).
- **Pooling the session** is the "one session per command" decision.

## Open questions

- Should the reply cite tool results like policies (a search result with source
  `get_order_status:ORD-1042`)? Today `build_reply` maps citations to passages only.
- One server today. Several servers need a name prefix per tool so names cannot clash.
- Should `choose_strategy` and `use_tools` become one call? Two small calls cost more
  than one; measure first.
- Most customers do not know their order id. `list_recent_orders(customer_id)` would
  find it, but then the customer id leaves our system: who may see it?

## Docs

- [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)
- [Model Context Protocol](https://modelcontextprotocol.io)
- [Tool use with Claude](https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview)
- [AnyIO blocking portal](https://anyio.readthedocs.io/en/stable/threads.html)
