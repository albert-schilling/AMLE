# Workflow

How one ticket moves through the classifier. The graph itself is generated as
mermaid to `GRAPH_PATH` (default `output/graph.mmd`); these diagrams add what the
generated one cannot show: the search decisions, the customer memory, the model
calls, a ticket's run over several processes, and where data goes.

## The graph

Solid arrows always run; dashed arrows are a router's choice. The only cycle is the
reword from `critique_retrieval` back to `formulate_query`.

```mermaid
flowchart TD
    start([START]) --> get_customer
    get_customer --> recall_memory
    recall_memory --> choose_strategy
    choose_strategy -. direct .-> triage
    choose_strategy -. "retrieve, iterative" .-> formulate_query
    formulate_query --> retrieve_knowledge
    retrieve_knowledge --> critique_retrieval
    critique_retrieval -. reformulate .-> formulate_query
    critique_retrieval -. retrieval_done .-> triage
    triage --> draft_reply
    draft_reply -. high priority .-> human_review
    draft_reply -. else .-> mark_handled
    human_review --> write_memory
    mark_handled --> write_memory
    write_memory --> stop([END])
```

| Node | What it does | Model call |
| --- | --- | --- |
| `get_customer` | reads the customer record, if the ticket has an id | no |
| `recall_memory` | the customer's earlier tickets that fit this one (pgvector) | no, local embedding |
| `choose_strategy` | decides how hard to search | yes, small |
| `formulate_query` | writes a search query, or rewords a failed one | yes, small |
| `retrieve_knowledge` | searches the policy passages (pgvector) | no, local embedding |
| `critique_retrieval` | did a passage pass `KNOWLEDGE_MIN_SCORE`? | no |
| `triage` | category and priority, structured output | yes |
| `draft_reply` | reply with citations of the passages | yes |
| `human_review` | pauses until a person answers | no |
| `mark_handled` | no human needed | no |
| `write_memory` | remembers the finished ticket for its customer, once | no, local embedding |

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
    floor --> reply["draft_reply: &lt;customer_history&gt; block,<br/>background, do not cite, untrusted"]

    write[write_memory] --> id2{customer id?}
    id2 -- no --> skip[nothing written]
    id2 -- yes --> there{"row for (customer, ticket)?"}
    there -- yes --> already["already there: no embedding, no insert"]
    there -- no --> embed[embed the line once] --> insert["INSERT … ON CONFLICT DO NOTHING<br/>autocommit: saved at once"]
```

The `customer_id` clause is the privacy boundary: customer 2002 writing the same words
as 1001 recalls nothing of 1001's. A rerun or a resume finds the row and writes
nothing, so recall never sees duplicates.

## Model calls per ticket

```mermaid
sequenceDiagram
    participant W as workflow
    participant C as Claude
    participant K as knowledge base
    participant M as customer memory
    W->>M: recall (customer id, ticket text)
    M-->>W: earlier tickets with scores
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
    W->>C: triage (customer, passages, ticket)
    C-->>W: category, priority
    W->>C: draft_reply (memories as background, passages as search results, ticket)
    C-->>W: reply with citations
    W->>M: write (customer id, ticket id, memory line)
```

Per ticket: 1 strategy call, 0 to `KNOWLEDGE_MAX_ATTEMPTS` query calls, 1 triage call
and 1 reply call. Memory makes no model call. A resume makes no model call, but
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

Ticket, customer, query, memory, reply and reviewer text stay local. Only ids, labels,
counts, scores and citations leave the process.

```mermaid
flowchart LR
    app[ticket-classifier]
    app -- "all log lines, with text" --> console[console / LOG_FILE]
    app -- "every event, with text" --> event_log[EVENT_LOG_FILE, local only]
    app -- "results" --> results[RESULTS_PATH]
    app -- "memory lines, with text" --> postgres[PostgreSQL: customer_memories, local]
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
