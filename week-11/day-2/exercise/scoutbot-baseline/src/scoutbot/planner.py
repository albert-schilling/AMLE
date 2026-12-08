"""Week 11 Day 2: a model-backed planner in front of Day 1's supervisor.

Day 1's `classify_specialty` picked one specialty from keywords, so "how long do refunds take?" went to
the refund worker, and a ticket needing two specialists could not be expressed. The planner asks the
model for an *ordered list* of specialists and writes it to `plan`, which `supervisor_node` already runs:

    START -> look_up_customer -> planner -> supervisor <-> workers -> END

- `plan_ticket` is one `messages.create` call with a forced `make_plan` tool, through `_client()` (the
  seam tests patch, as in `core`), timed with `measure()` and recorded on a `Meter` if given.
- With no `model`, the model is picked by `assess_difficulty`: a cheap rule, never a model call.
- `planner_node` takes an injectable `make_plan`, so a test drives the team with a one-line stub.
"""
from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Any, Callable, Optional

from anthropic import Anthropic
from langgraph.graph import START, StateGraph

from .metering import Difficulty, Meter, measure, pick_model
from .orchestrator import (
    SPECIALTIES,
    TeamState,
    _default_order_lookup,
    build_workers,
    look_up_customer_node,
    supervisor_node,
)
from .tools import look_up_customer
from .tracing import trace_node

if TYPE_CHECKING:
    from opentelemetry.trace import Tracer

    from .knowledge import KnowledgeBase

FALLBACK_PLAN = ["research"]
MAX_STEPS = len(SPECIALTIES)

MAKE_PLAN_TOOL = {
    "name": "make_plan",
    "description": "Record the ordered list of specialists to consult for one support ticket.",
    "input_schema": {
        "type": "object",
        "properties": {
            "steps": {
                "type": "array",
                "description": "Specialists in the order they should work. Usually exactly one.",
                "items": {"type": "string", "enum": list(SPECIALTIES)},
                "minItems": 1,
                "maxItems": MAX_STEPS,
            }
        },
        "required": ["steps"],
    },
}

PLANNER_SYSTEM = """\
You plan which specialists handle a customer support ticket. Call make_plan exactly once.

The specialists:
- research: answers questions from the policy documents (refund rules and how long refunds take,
  shipping times, warranty, billing and account how-tos). Use it for any question about how
  something works, even when the question is about refunds or orders.
- order: looks up the status of one order by its id (e.g. ORD-1042): where it is, carrier, delivery date.
- refund: decides an actual refund the customer asks for (money back for a charge or an order).

Rules:
- Most tickets need exactly one specialist.
- Add a second or third only if the ticket asks for several distinct things.
- Keep the order the work should happen in: e.g. "check the policy, then refund me" is research, refund.
- Never repeat a specialist.
"""

# Words that make a ticket likely to need more than one specialist, or a careful plan.
SEQUENCE_HINTS = (" then ", "after that", "and also", "as well as", "afterwards")
INTENT_HINTS = {
    "refund": ("refund me", "a refund", "my refund", "money back", "charged"),  # asking for one, not about one
    "order": ("ord-", "where is my order", "tracking", "delivery", "shipped", "package"),
    "research": ("policy", "how long", "how do", "how does", "warranty"),
}
LONG_TICKET_WORDS = 80


def _client() -> Anthropic:
    """The SDK boundary tests patch (`scoutbot.planner._client`). Reads ANTHROPIC_API_KEY."""
    return Anthropic()


def assess_difficulty(ticket_text: str) -> Difficulty:
    """`hard` if the ticket looks multi-step: several intents, sequence words, several questions or long.

    A cheap, deterministic rule. Never spend a model call deciding whether to spend a model call.
    """
    low = f" {ticket_text.lower()} "
    intents = sum(any(h in low for h in hints) for hints in INTENT_HINTS.values())
    if intents >= 2:
        return "hard"
    if any(h in low for h in SEQUENCE_HINTS):
        return "hard"
    if low.count("?") >= 2:
        return "hard"
    if len(low.split()) > LONG_TICKET_WORDS:
        return "hard"
    return "easy"


def _parse_plan(response: Any) -> list[str]:
    """The `make_plan` steps as valid specialties, in order, without repeats.

    Unknown names are dropped. No tool call, or nothing left, gives `["research"]`: the specialist that
    only reads, never one that moves money.
    """
    steps: list[str] = []
    for block in getattr(response, "content", None) or []:
        if getattr(block, "type", None) == "tool_use" and getattr(block, "name", None) == "make_plan":
            raw = (getattr(block, "input", None) or {}).get("steps") or []
            if isinstance(raw, list):
                steps = [s for s in raw if isinstance(s, str) and s in SPECIALTIES]
            break
    unique = list(dict.fromkeys(steps))[:MAX_STEPS]
    return unique or list(FALLBACK_PLAN)


def plan_ticket(ticket_text: str, *, model: Optional[str] = None, meter: Optional[Meter] = None) -> list[str]:
    """Ask the model for the ordered specialists for one ticket. One call, the tool is forced.

    `model=None` picks the model by `assess_difficulty`. A passed `meter` records the call as `"plan"`.
    """
    model = model or pick_model(assess_difficulty(ticket_text))
    with measure() as sw:
        response = _client().messages.create(
            model=model,
            max_tokens=256,
            system=PLANNER_SYSTEM,
            messages=[{"role": "user", "content": ticket_text}],
            tools=[MAKE_PLAN_TOOL],
            tool_choice={"type": "tool", "name": "make_plan"},
        )
    if meter is not None:
        meter.record("plan", model, response.usage, sw.ms)
    return _parse_plan(response)


def planner_node(state: TeamState, make_plan: Callable[[str], list[str]] = plan_ticket) -> dict:
    """Write the plan to state, and one transcript step that shows it."""
    plan = make_plan(state["ticket_text"])
    return {"plan": plan, "transcript": [f"planner->{','.join(plan)}"]}


def build_planning_team(
    get_customer: Callable[[str], dict] = look_up_customer,
    make_plan: Optional[Callable[[str], list[str]]] = None,
    get_order_status: Callable[[str], dict] = _default_order_lookup,
    kb: Optional[KnowledgeBase] = None,
    meter: Optional[Meter] = None,
    tracer: Optional[Tracer] = None,
):
    """Day 1's supervisor with the planner in front, compiled.

        START -> look_up_customer -> planner -> supervisor <-> workers -> END

    `make_plan` defaults to `plan_ticket` with `meter`; an injected `make_plan` ignores `meter`.
    `tracer` wraps the three team nodes in spans, so the planner's call event lands on `node.planner`.
    Workers, `supervisor_node` and `look_up_customer_node` are reused unchanged.
    """
    plan_fn = make_plan if make_plan is not None else partial(plan_ticket, meter=meter)

    def traced(action: Callable, name: str) -> Callable:
        return trace_node(action, name, tracer) if tracer is not None else action

    workers = build_workers(get_order_status=get_order_status, kb=kb)
    b = StateGraph(TeamState)
    b.add_node("look_up_customer", traced(partial(look_up_customer_node, get_customer=get_customer), "look_up_customer"))
    b.add_node("planner", traced(partial(planner_node, make_plan=plan_fn), "planner"))
    b.add_node("supervisor", traced(supervisor_node, "supervisor"))
    for name in SPECIALTIES:
        b.add_node(name, workers[name])
        b.add_edge(name, "supervisor")
    b.add_edge(START, "look_up_customer")
    b.add_edge("look_up_customer", "planner")
    b.add_edge("planner", "supervisor")
    return b.compile()
