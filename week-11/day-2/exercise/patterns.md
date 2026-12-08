# Planner, supervisor, orchestrator

Pattern names follow the
[Dapr agent patterns](https://docs.dapr.io/developing-ai/dapr-agents/dapr-agents-patterns/).

## An orchestrator does three things

```mermaid
flowchart LR
    T([ticket]) --> S[1 split<br/>who, in which order]
    S --> H[2 hand out<br/>collect results]
    H --> C[3 combine<br/>one answer]
    C --> A([reply])
```

## Who does what here

```mermaid
flowchart LR
    T([ticket]) --> P["planner<br/>(model)"]
    P -- plan --> S["supervisor<br/>(code loop)"]
    S <--> R[research]
    S <--> O[order]
    S <--> F[refund]
    S --> L([answers: a list])

    style P fill:#dbeafe,stroke:#2563eb
    style S fill:#dcfce7,stroke:#16a34a
    style L fill:#fee2e2,stroke:#dc2626
```

| Job | Who | |
| --- | --- | --- |
| 1 split | planner | decides, controls nothing, sees no result |
| 2 hand out | supervisor | runs the plan, does not think |
| 3 combine | nobody | gap |

**Planner + supervisor = an orchestrator, of the "plan, then run" kind.**
The planner alone is not.

## Two gaps to a full orchestrator

- **No re-planning.** The plan is fixed before any worker runs. A full orchestrator
  reads each result and picks the next step (e.g. skips the refund if the policy forbids it).
- **No synthesis.** The customer would get several answers, not one reply.

## How the planner answers: structured output

The exercise forces a `make_plan` tool to get the plan as JSON. Claude Haiku 5.5 and
Sonnet 5.5 reject a forced tool (400). We ask for JSON directly instead.

```mermaid
flowchart LR
    subgraph before["Exercise: forced tool"]
        A1[ticket] --> B1["tool_choice: make_plan"] --> C1["tool_use block<br/>.input = {steps}"]
    end
    subgraph now["Now: structured output"]
        A2[ticket] --> B2["output_config.format<br/>json_schema"] --> C2["text block<br/>{steps} as JSON"]
    end

    style B1 fill:#fee2e2,stroke:#dc2626
    style B2 fill:#dcfce7,stroke:#16a34a
```

| | Forced tool | Structured output |
| --- | --- | --- |
| Claude 5.5 models | 400 | works |
| JSON matches the schema | yes | yes, guaranteed |
| Meaning | "call this action" | "answer in this shape" |

A tool is for an action the model may choose. A plan is just an answer in a fixed
shape, so structured output fits better. Not a new pattern: still one model call
(the planner step of plan-then-run).

## Patterns in the team

| Pattern | Here | Difference to the pattern |
| --- | --- | --- |
| Routing | Day 1 `dispatch` | keywords, not a model; one worker |
| Routing | `pick_model` | routes to a model, not a handler |
| Orchestrator-workers | `build_planning_team` | plan fixed up front; no synthesis |
| Prompt chaining | worker `investigate -> respond` | code steps, no model |
| Augmented LLM | research worker | retrieval, but answers without a model |
| Human-in-the-loop | Week 8 graph | not in the team yet |

Not used: parallelization (the supervisor runs workers one by one),
evaluator-optimizer.

## How they relate

```mermaid
flowchart LR
    R["Routing<br/>one handler"] --> PE["Plan, then run<br/>fixed list"]
    PE --> OW["Orchestrator-workers<br/>re-plans, combines"]
    OW --> AG["Autonomous agent<br/>decides everything"]

    style PE fill:#dbeafe,stroke:#2563eb
```

Left: code decides, predictable. Right: model decides, flexible.
Today we are on the blue step.
