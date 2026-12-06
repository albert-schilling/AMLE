# W10 D5 summary - Integration

The week's pieces already ran together in the graph; what was missing was a proof.
Plan: [plan_w10d5.md](plan_w10d5.md).

- **`tests/test_composition.py`:** one ticket through the real graph, the real order
  server and its ledger, the refund guard and the audit; only the models are faked.
  A refund is looked up, blocked and audited, paid once when approved, skipped when
  approved again after the saved runs are lost, and not paid when declined.
- **Fixtures shared:** `order_server`, `refunds_enabled` (conftest), `ORDERS` (helpers).
- **[docs/decisions.md](../decisions.md):** problem → pattern → where it lives, the
  open problems (#11, #15, #23), and two diagrams.
- No `stack.py`, no `run_stack.py`, no subagent: the graph is the assembly.
- Version 0.3.1. `make lint` clean, `make test`: 478 passed.

- **Demo** (`tickets_refunds.json`, refunds on): T-8001's 20 euros blocked, reviewed,
  approved and `skipped`, as the kept ledger had paid that request id on 2 December.
  T-8002 and T-8003 reached review with nothing to approve (TODO #48, fixed: the
  reviewer enters a refund with `--refund ORDER_ID AMOUNT`; the same guard checks it).
- **`make reset`** now also deletes the refund ledger (`output/refunds.db`).

Not done: branch and pull request (ask first).
