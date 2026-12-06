# Decision guide: which pattern for which problem

Each pattern in this app answers one problem. Name the problem precisely, and the
pattern is almost a lookup. The diagrams of the workflow itself are in
[workflow.md](workflow.md).

## Problems we solve

| When you need… | Reach for | Here | Why |
| --- | --- | --- | --- |
| a tool you did not write | an MCP client | `use_tools`, `tools/session.py` | it lives in another program; call it over the protocol |
| to offer your own tools to others | an MCP server | `ticket-classifier mcp-serve` (`tools/server.py`) | one protocol, any client; public models, not internal ones |
| a tool that must not run unless allowed | a pre-tool-use guard | `refund_guard` in `guarded_tools` | permission belongs in code, not in the prompt |
| an effect at most once | an idempotent ledger | the order server's ledger, keyed by request id (ticket, order, amount) | a stable key turns a retry into a no-op |
| a validated answer from the model | a typed output | `TicketClassification` via a Pydantic AI agent | the framework checks the contract and retries once |
| a fixed rule on that answer | code after the model | `policy/triage.py` in the output validator | cheaper than asking again, and always right |
| to see what happened | an audit post-hook, an event log, spans | `audit_hook`, `EVENT_LOG_FILE`, `observability/` | every call is recorded, blocked ones too; spans get counts only |
| a person to decide | a pause in the graph | `human_review` (`interrupt`) | the run waits, saved, until someone answers |
| to survive a crash or a pause | saved runs | the SQLite checkpointer | a run continues where it stopped |
| answers grounded in policy | retrieval with a critique | `formulate_query → retrieve_knowledge → critique_retrieval` | a weak search is reworded, a bounded number of times |
| to remember a customer | per-customer memory | `memory/store.py`, filtered by `customer_id` | earlier tickets as background, never another customer's |

## Problems we do not solve yet

| When you need… | Reach for | TODO |
| --- | --- | --- |
| two MCP servers with the same tool name | a name prefix per server | #11 |
| to route a ticket to a team | a table from category to team in `policy/` | #15 |
| to know how good triage is | an eval set with pass rates per model | #23 |

## Where each pattern sits in a ticket's run

```mermaid
flowchart LR
    ticket([ticket]) --> memory[recall_memory<br/><i>per-customer memory</i>]
    memory --> tools[use_tools<br/><i>MCP client</i>]
    tools --> guard{{refund guard<br/><i>pre-hook</i>}}
    guard -->|allowed| server[(order server<br/><i>MCP, ledger</i>)]
    guard -->|blocked| tools
    tools -. "every call" .-> audit[/audit<br/><i>post-hook</i>/]
    tools --> search[retrieval<br/><i>with critique</i>]
    search --> triage[triage<br/><i>typed output</i>]
    triage --> rules[policy/triage.py<br/><i>rules in code</i>]
    rules --> reply[draft_reply]
    reply --> review{review needed?}
    review -->|refund or high| human[human_review<br/><i>pause, saved run</i>]
    human -->|refund approved| pay[issue_refunds<br/><i>same guard, request id</i>]
    pay --> server
    review -->|else| done([result])
    human --> done
    pay --> done
```

## How the pieces are proven together

`tests/test_composition.py` runs one ticket through the real graph, the real order
server and its ledger (in memory), the refund guard and the audit. Only the models
are faked:

```mermaid
sequenceDiagram
    participant T as test
    participant G as graph
    participant S as order server + ledger
    T->>G: run T-1 (the model looks up ORD-1, asks to refund 20)
    G->>S: get_order_status ORD-1
    G-->>T: paused: one refund to approve, audit shows the blocked call
    T->>G: approve the refund
    G->>S: issue_refund, request id T-1:ORD-1:20.00
    S-->>T: ledger: 20 refunded
    T->>G: saved runs lost, approve again
    G->>S: same request id
    S-->>T: skipped, still 20 refunded
```
