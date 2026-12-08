"""Week 11 Day 2 demo: the model plans, the supervisor runs the plan. Needs ANTHROPIC_API_KEY.

Three tickets needing one, two and three specialists. One `Meter` for the whole run. Each plan call
is also saved to `scoutbot_metering.jsonl` and, as a span event, to `scoutbot_spans.jsonl`.
Costs money: three small planner calls.
"""
from dotenv import load_dotenv

from scoutbot.metering import DEFAULT_METERING_PATH, Meter
from scoutbot.orchestrator import initial_state
from scoutbot.planner import build_planning_team
from scoutbot.tracing import DEFAULT_SPAN_PATH, build_tracer, run_span

load_dotenv()

TICKETS = [
    ("T-2101", "How long do refunds take?", "1001", 0.0),
    ("T-2102", "Please check your refund policy first, then refund the EUR 40 I was overcharged.", "1002", 40.0),
    (
        "T-2103",
        "Where is my order ORD-1042? If it is lost, what does your policy say, and then refund me the EUR 120.",
        "1001",
        120.0,
    ),
]


def main() -> None:
    meter = Meter(path=DEFAULT_METERING_PATH, run_id="run_planner")
    tracer = build_tracer(to_console=False, span_path=DEFAULT_SPAN_PATH)
    team = build_planning_team(meter=meter, tracer=tracer)
    for ticket_id, text, customer_id, refund_amount in TICKETS:
        with run_span(tracer, ticket_id):
            out = team.invoke(initial_state(ticket_id, text, customer_id, refund_amount))
        print("=" * 88)
        print(f"{ticket_id}  ({customer_id}): {text}")
        print(f"  model     : {meter.calls[-1].model}")
        print(f"  transcript: {' -> '.join(out['transcript'])}")
        for a in out["answers"]:
            print(f"  [{a['specialty']}] {a['answer']}")
    print("=" * 88)
    print(meter.report())
    print(f"\nSaved: {DEFAULT_METERING_PATH.name}, {DEFAULT_SPAN_PATH.name}")


if __name__ == "__main__":
    main()
