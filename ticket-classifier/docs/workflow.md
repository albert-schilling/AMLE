# Workflow

How one ticket moves through the classifier. The graph itself is generated as
mermaid to `GRAPH_PATH` (default `output/graph.mmd`); these diagrams add what the
generated one cannot show: the search decisions, the model calls, a ticket's run
over several processes, and where data goes.

## The graph

Solid arrows always run; dashed arrows are a router's choice. The only cycle is the
reword from `critique_retrieval` back to `formulate_query`.

```mermaid
flowchart TD
    start([START]) --> get_customer
    get_customer --> choose_strategy
    choose_strategy -. direct .-> triage
    choose_strategy -. "retrieve, iterative" .-> formulate_query
    formulate_query --> retrieve_knowledge
    retrieve_knowledge --> critique_retrieval
    critique_retrieval -. reformulate .-> formulate_query
    critique_retrieval -. retrieval_done .-> triage
    triage --> draft_reply
    draft_reply -. high priority .-> human_review
    draft_reply -. else .-> mark_handled
    human_review --> stop([END])
    mark_handled --> stop
```

| Node | What it does | Model call |
| --- | --- | --- |
| `get_customer` | reads the customer record, if the ticket has an id | no |
| `choose_strategy` | decides how hard to search | yes, small |
| `formulate_query` | writes a search query, or rewords a failed one | yes, small |
| `retrieve_knowledge` | searches the policy passages (pgvector) | no, local embedding |
| `critique_retrieval` | did a passage pass `KNOWLEDGE_MIN_SCORE`? | no |
| `triage` | category and priority, structured output | yes |
| `draft_reply` | reply with citations of the passages | yes |
| `human_review` | pauses until a person answers | no |
| `mark_handled` | no human needed | no |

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

## Model calls per ticket

```mermaid
sequenceDiagram
    participant W as workflow
    participant C as Claude
    participant K as knowledge base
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
    W->>C: draft_reply (passages as search results, ticket)
    C-->>W: reply with citations
```

Per ticket: 1 strategy call, 0 to `KNOWLEDGE_MAX_ATTEMPTS` query calls, 1 triage call
and 1 reply call. A resume makes no model call.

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

Ticket, customer, query, reply and reviewer text stay local. Only ids, labels,
counts, scores and citations leave the process.

```mermaid
flowchart LR
    app[ticket-classifier]
    app -- "all log lines, with text" --> console[console / LOG_FILE]
    app -- "every event, with text" --> event_log[EVENT_LOG_FILE, local only]
    app -- "results" --> results[RESULTS_PATH]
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
