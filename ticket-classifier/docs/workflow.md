# Workflow

How one ticket moves through the classifier. The graph itself is generated as
mermaid to `GRAPH_PATH` (default `output/graph.mmd`); these diagrams add what the
generated one cannot show: the search decisions, the customer memory, the tool
calls over MCP, the model calls, a ticket's run over several processes, and where
data goes.

## The graph

Solid arrows always run; dashed arrows are a router's choice. The only cycle is the
reword from `critique_retrieval` back to `formulate_query`.

```mermaid
flowchart TD
    start([START]) --> get_customer
    get_customer --> recall_memory
    recall_memory --> use_tools
    use_tools --> choose_strategy
    choose_strategy -. direct .-> triage
    choose_strategy -. "retrieve, iterative" .-> formulate_query
    formulate_query --> retrieve_knowledge
    retrieve_knowledge --> critique_retrieval
    critique_retrieval -. reformulate .-> formulate_query
    critique_retrieval -. retrieval_done .-> triage
    triage --> draft_reply
    draft_reply -. "high priority, asks for money or refund to approve" .-> write_pending_memory
    draft_reply -. else .-> mark_handled
    write_pending_memory --> human_review
    human_review -. refunds approved .-> issue_refunds
    human_review -. else .-> write_memory
    issue_refunds --> write_memory
    mark_handled --> write_memory
    write_memory --> stop([END])
```

| Node | What it does | Model call |
| --- | --- | --- |
| `get_customer` | reads the customer record, if the ticket has an id | no |
| `recall_memory` | the customer's earlier tickets that fit this one (pgvector) | no, local embedding |
| `use_tools` | calls tools of a connected MCP server, e.g. an order's status; a refund only waits for approval | yes, small; none without a server |
| `choose_strategy` | decides how hard to search | yes, small |
| `formulate_query` | writes a search query, or rewords a failed one | yes, small |
| `retrieve_knowledge` | searches the policy passages (pgvector) | no, local embedding |
| `critique_retrieval` | did a passage pass `KNOWLEDGE_MIN_SCORE`? | no |
| `triage` | category, priority and whether the ticket asks for money back, structured output (Pydantic AI); rules fixed in code | yes; a second only after invalid output |
| `draft_reply` | reply with citations of the passages | yes |
| `write_pending_memory` | remembers a high-priority ticket as `in review`, before the pause | no, local embedding |
| `human_review` | pauses until a person answers: take over? issue the refunds? | no |
| `issue_refunds` | issues the approved refunds through the guard | no |
| `mark_handled` | no human needed | no |
| `write_memory` | remembers the finished ticket with its outcome | no, local embedding |

## How hard to search

The strategy and the critique's verdict decide the search together.
`Retrieval.can_reword` is the one place that decides between a reword and going on.

```mermaid
flowchart TD
    strategy{strategy?}
    strategy -- direct --> triage[triage, no passages]
    strategy -- "retrieve or iterative" --> search[write query, search]
    search --> passed{"a passage at or above<br/>KNOWLEDGE_MIN_SCORE?"}
    passed -- yes --> triage2[triage with the passages]
    passed -- no --> limit{"attempts left?<br/>retrieve: 1 search<br/>iterative: KNOWLEDGE_MAX_ATTEMPTS"}
    limit -- yes --> reword[reword: the model sees the failed queries<br/>and the weak passages] --> search
    limit -- no --> triage3[triage, no passages:<br/>the reply cites nothing]
```

No usable strategy from the model means `iterative`: a wrong choice searches more,
never less. No usable query means the ticket text is searched instead.

## Customer memory

Memory brackets the run: recalled right after the customer lookup, so every strategy
has it, and written only once the ticket is done. Two tickets of one customer:

```mermaid
sequenceDiagram
    participant W as workflow
    participant M as customer_memories
    Note over W: ticket T-1, customer 1001
    W->>M: recall(1001, ticket text), without T-1
    M-->>W: nothing: first contact
    Note over W: triage, reply, maybe a human answer
    W->>M: write(1001, T-1, "(ticket T-1, billing, handled) ...")
    M-->>W: written
    Note over W: ticket T-2, customer 1001, a later run or process
    W->>M: recall(1001, ticket text), without T-2
    M-->>W: T-1, score 0.82
    Note over W: draft_reply gets T-1 as background, never as a source
```

What a recall returns, and what a write does:

```mermaid
flowchart TD
    recall[recall_memory] --> id{customer id?}
    id -- no --> none[nothing recalled]
    id -- yes --> scope["rows WHERE customer_id = this customer<br/>and ticket_id ≠ this ticket<br/>and embedding_model = EMBEDDING_MODEL"]
    scope --> floor["closest MEMORY_TOP_K at or above MEMORY_MIN_SCORE"]
    floor --> reply["draft_reply: #lt;customer_history#gt; block,<br/>background, do not cite, untrusted"]

    write["write_pending_memory, write_memory"] --> id2{customer id?}
    id2 -- no --> skip[nothing written]
    id2 -- yes --> there{"same line for (customer, ticket)?"}
    there -- yes --> already["already there: no embedding, no write"]
    there -- no --> embed[embed the line] --> insert["INSERT … ON CONFLICT DO UPDATE<br/>autocommit: saved at once"]
```

The `customer_id` clause is the privacy boundary: customer 2002 writing the same words
as 1001 recalls nothing of 1001's. One row per ticket: a paused ticket's `in review`
line is replaced after the answer, and a rerun writes nothing, so recall never sees
duplicates.

## Tools over MCP

The tools live in a separate program, an MCP server. The classifier starts it once
per command and keeps one session open; the model never sees the difference between
a tool we wrote and one we only reach over the protocol.

```mermaid
flowchart LR
    subgraph classifier["ticket-classifier (sync)"]
        node[use_tools] --> loop["llm.use_tools<br/>tool-use loop, ≤ TOOL_MAX_CALLS"]
        loop --> client["McpTools<br/>schemas(), call()"]
        client --> portal["blocking portal<br/>event loop in a thread"]
    end
    portal -- "MCP over stdio<br/>list_tools, call_tool" --> server
    subgraph server_process["subprocess, safe environment only"]
        server["order_status_server.py<br/>FastMCP: get_order_status"] --> orders[(fixtures/orders.json)]
    end
    loop -- "tools, tool_use, tool_result" --- claude[Claude]
```

One ticket that names an order:

```mermaid
sequenceDiagram
    participant W as use_tools
    participant C as Claude
    participant M as McpTools
    participant S as order server
    Note over M,S: at start: initialize, list_tools (once per command)
    W->>C: ticket, customer id, tools in Anthropic shape
    C-->>W: tool_use get_order_status {order_id: ORD-1042}
    W->>M: call(get_order_status, {order_id: ORD-1042})
    M->>S: call_tool
    S-->>M: {found: true, status: in_transit, carrier: DHL, ...}
    M-->>W: ToolCall with result
    W->>C: tool_result
    C-->>W: done
    Note over W: tool_use.calls → triage and draft_reply, as a tool_results block
```

What can come back from one call:

```mermaid
flowchart TD
    request["one tool call: name, arguments"] --> known{tool on the server?}
    known -- no --> unknown["error: Unknown tool"]
    known -- yes --> answer{server answers in TOOL_TIMEOUT_SECONDS?}
    answer -- no --> timeout["error: Timed out"]
    answer -- yes --> raised{tool raised?}
    raised -- yes --> err["error: the tool's message"]
    raised -- no --> result["result, e.g. {found: false}"]
    unknown & timeout & err --> model["sent to Claude as is_error,<br/>the ticket goes on"]
```

### Hooks and refunds

Every tool call passes hooks: pre-hooks may stop it, post-hooks record it.
`issue_refund` is the only tool with an effect, so the refund guard stands in
front of it. Money moves only after a person approved this exact refund.

```mermaid
sequenceDiagram
    participant U as use_tools
    participant G as refund guard (pre-hook)
    participant S as order server
    participant R as human_review
    participant I as issue_refunds
    U->>G: issue_refund {ORD-1042, 20}
    G->>S: get_order_status ORD-1042
    S-->>G: customer 1001, paid 89.90, refunded 0
    G-->>U: blocked: waits for a support lead (RefundRequest)
    Note over U,R: the ticket pauses, whatever its priority
    R->>I: refund_approved (or a refund the reviewer enters)
    I->>G: issue_refund {ORD-1042, 20, request id T-1:ORD-1042:20.00}, approved
    G->>S: get_order_status, then issue_refund
    S-->>I: refunded (same request id again: skipped)
```

A ticket that asks for money back (triage's `asks_for_refund`) goes to review
even when the tool model did not call `issue_refund`: the model skips requests it
doubts, and the request must still reach a person. The review then says no refund
was requested, and the reviewer can enter one (order and amount). It goes to
`issue_refunds` with the approved ones and passes the same guard: an order that is
not the customer's, or more than is left, is refused there.

The guard refuses outright, with nothing to approve: no known customer, an order
that is not this customer's, an amount above what is left of the amount paid. The
policy table (`policy/refunds.py`) names the approver; the review also shows what
was refunded for the order before, e.g. for an earlier ticket. `issue_refunds` sends
a request id (ticket, order, amount) that the model never sees: the server pays
each request id at most once, so a retry is skipped, but another ticket's refund of
the same amount is paid if enough is left. The audit post-hook records every call,
blocked ones too, as a custom event (console and log file).
`tests/test_composition.py` proves the whole path offline, with the real order
server and its ledger; see [decisions.md](decisions.md).

### Our own server

The other direction: `ticket-classifier mcp-serve` publishes our knowledge base
search and customer lookup to another team's agent. The workflow does not use it;
it calls the same functions in process.

```mermaid
flowchart LR
    client["another team's agent<br/>(MCP client)"] -- "MCP over stdio" --> server
    subgraph serve["ticket-classifier mcp-serve"]
        server["tools/server.py<br/>FastMCP"] --> search["search_policy<br/>→ KnowledgeBase.search"]
        server --> lookup["look_up_customer<br/>→ get_customer"]
    end
    search --> db[(PostgreSQL)]
    lookup --> customers[(fixtures/customers.json)]
```

## Model calls per ticket

```mermaid
sequenceDiagram
    participant W as workflow
    participant C as Claude
    participant K as knowledge base
    participant M as customer memory
    W->>M: recall (customer id, ticket text)
    M-->>W: earlier tickets with scores
    opt an MCP server is configured
        loop until done, or TOOL_MAX_CALLS
            W->>C: use_tools (ticket, customer id, tools)
            C-->>W: tool calls, run on the MCP server
        end
    end
    W->>C: choose_strategy (ticket)
    C-->>W: direct / retrieve / iterative
    opt retrieve or iterative
        loop until a passage passes, or attempts are spent
            W->>C: formulate_query (ticket, failed queries, weak passages)
            C-->>W: search query
            W->>K: search (query, KNOWLEDGE_TOP_K)
            K-->>W: passages with scores
        end
    end
    W->>C: triage (customer, tool results, passages, ticket)
    C-->>W: category, priority
    W->>C: draft_reply (tool results, memories as background, passages as search results, ticket)
    C-->>W: reply with citations
    W->>M: write (customer id, ticket id, memory line)
```

Per ticket: 0 tool calls without a server, else 1 plus 1 per round of tool calls; 1
strategy call, 0 to `KNOWLEDGE_MAX_ATTEMPTS` query calls, 1 triage call and 1 reply
call. Memory makes no model call. A resume makes no model call, but
writes the memory.

## A ticket's run over time

Each ticket is its own thread, saved after every node in `CHECKPOINT_PATH`. The
status comes from the saved thread (`checkpoint.run_status`).

```mermaid
stateDiagram-v2
    [*] --> new
    new --> finished: run, no human needed
    new --> paused: run, high priority
    new --> unfinished: run fails or stops midway
    unfinished --> finished: next run continues at the failed node
    unfinished --> paused: next run continues, high priority
    paused --> finished: resume --approve / --decline
    paused --> paused: a normal run leaves it waiting
    finished --> finished: next run reuses the saved result
    finished --> [*]: make reset deletes saved runs
```

## Where data goes

Ticket, customer, query, memory, tool, reply and reviewer text stay local. An MCP
server gets only the arguments Claude chose, never the ticket or the API key. Only ids, labels,
counts, scores and citations leave the process.

```mermaid
flowchart LR
    app[ticket-classifier]
    app -- "all log lines, with text" --> console[console / LOG_FILE]
    app -- "every event, with text" --> event_log[EVENT_LOG_FILE, local only]
    app -- "results" --> results[RESULTS_PATH]
    app -- "memory lines, with text" --> postgres[PostgreSQL: customer_memories, local]
    app -- "tool arguments, e.g. order ids" --> mcp[MCP server, local subprocess]
    app -- "safe_log lines: ids, counts, labels" --> collector[OTel collector]
    app -- "spans: ids, labels, scores, citations" --> collector
    collector --> loki[Loki: logs]
    collector --> tempo[Tempo: traces]
    collector --> prometheus[Prometheus: metrics]
    loki --> grafana[Grafana]
    tempo --> grafana
    prometheus --> grafana
```

Telemetry is off by default (`OTEL_ENABLED`). Details: [monitoring/README.md](../monitoring/README.md).
