"""Week 11 Day 2 demo: the cost lever, from recorded token counts. No API key, no network.

Prints the per-call report of one recorded run, the same calls on Haiku 5.5 vs Sonnet 5.5,
and what that means at a daily ticket volume.
"""
from anthropic.types import Usage

from scoutbot.metering import TIERS, Meter, cost_of

# Token counts recorded from typical ScoutBot calls (label, usage).
RECORDED = [
    ("plan", Usage(input_tokens=520, output_tokens=40)),
    ("triage", Usage(input_tokens=610, output_tokens=60)),
    ("draft", Usage(input_tokens=1850, output_tokens=320)),
    ("draft-cached", Usage(input_tokens=250, output_tokens=320, cache_read_input_tokens=1600)),
]
TICKETS_PER_DAY = 10_000


def main() -> None:
    cheap, strong = TIERS["cheap"], TIERS["strong"]

    meter = Meter()
    for label, usage in RECORDED:
        meter.record(label, cheap, usage, latency_ms=0.0)
    print(f"One ticket on {cheap}:\n")
    print(meter.report())

    print(f"\n{'call':<14} {cheap:>18} {strong:>18} {'factor':>8}")
    for label, usage in RECORDED:
        c, s = cost_of(usage, cheap), cost_of(usage, strong)
        print(f"{label:<14} {c:>18.6f} {s:>18.6f} {s / c:>7.1f}x")

    per_ticket_cheap = sum(cost_of(u, cheap) for _, u in RECORDED)
    per_ticket_strong = sum(cost_of(u, strong) for _, u in RECORDED)
    print(f"\nAt {TICKETS_PER_DAY:,} tickets per day:")
    print(f"  all {cheap:<18} USD {per_ticket_cheap * TICKETS_PER_DAY:>9.2f} per day")
    print(f"  all {strong:<18} USD {per_ticket_strong * TICKETS_PER_DAY:>9.2f} per day")
    print(f"  saving                 USD {(per_ticket_strong - per_ticket_cheap) * TICKETS_PER_DAY:>9.2f} per day")


if __name__ == "__main__":
    main()
