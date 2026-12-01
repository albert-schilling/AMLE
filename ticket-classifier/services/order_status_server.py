"""Stand-in for the order system of another team: an MCP server with two tools.

A separate program, not part of the ``ticket_classifier`` package: the classifier
reaches it only over the Model Context Protocol, as it would a server written by
another team in another language. Started by the classifier over stdio when
``MCP_SERVER_COMMAND`` is set; to start it by hand:

    uv run python services/order_status_server.py

The type hints are the tools' schemas. ``issue_refund`` moves (mock) money: it pays
each refund request at most once, kept in a ledger, and never more than was paid.
Whether a refund is allowed is not its job; the classifier's refund guard decides
that before calling it.
"""

import json
import sqlite3
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from pydantic import JsonValue

ROOT = Path(__file__).parent.parent
ORDERS_PATH = ROOT / "fixtures" / "orders.json"
LEDGER_PATH = ROOT / "output" / "refunds.db"

LEDGER_SCHEMA = """
CREATE TABLE IF NOT EXISTS refunds (
    key TEXT PRIMARY KEY,  -- the caller's request id
    order_id TEXT NOT NULL,
    amount REAL NOT NULL,
    refunded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""


def build_server(
    orders: dict[str, dict[str, JsonValue]], ledger: sqlite3.Connection
) -> FastMCP:
    """The order server on the orders and the refund ledger given."""

    ledger.execute(LEDGER_SCHEMA)
    server = FastMCP("orders")

    @server.tool()
    def get_order_status(order_id: str) -> dict[str, JsonValue]:
        """Status of one order by its id, e.g. "ORD-1042": status, carrier, tracking
        number, estimated delivery, the customer id, the amount paid and the amount
        refunded so far, in euros. An unknown id returns {"found": false,
        "order_id": ...}: say so, never invent a status."""

        record = orders.get(order_id)
        if record is None:
            return {"found": False, "order_id": order_id}

        return {
            "found": True,
            "order_id": order_id,
            **record,
            "refunded": refunded(ledger, order_id),
        }

    @server.tool()
    def issue_refund(
        order_id: str, amount: float, request_id: str
    ) -> dict[str, JsonValue]:
        """Refund an amount in euros for an order, e.g. "ORD-1042", 12.5. Call it
        only when the ticket asks for money back for an order it names; take the
        amount from the ticket or the order, never guess one. A refund may wait
        for a person's approval. request_id names this refund request: the same id
        again is not paid twice, it returns status "skipped". Never more than is
        left of the amount paid."""

        record = orders.get(order_id)
        if record is None:
            return {"found": False, "order_id": order_id}

        if is_paid(ledger, request_id):
            return {"status": "skipped", "order_id": order_id, "amount": amount}

        left = float(str(record["amount_paid"])) - refunded(ledger, order_id)
        if not 0 < amount <= left:
            raise ValueError(f"refund of {amount:.2f} is more than the {left:.2f} left")

        record_refund(ledger, request_id, order_id, amount)

        return {"status": "refunded", "order_id": order_id, "amount": amount}

    return server


def is_paid(ledger: sqlite3.Connection, key: str) -> bool:
    row = ledger.execute("SELECT 1 FROM refunds WHERE key = ?", (key,)).fetchone()
    return row is not None


def refunded(ledger: sqlite3.Connection, order_id: str) -> float:
    """What was refunded for the order so far, in euros."""
    (total,) = ledger.execute(
        "SELECT coalesce(sum(amount), 0) FROM refunds WHERE order_id = ?",
        (order_id,),
    ).fetchone()
    return float(total)


def record_refund(
    ledger: sqlite3.Connection, key: str, order_id: str, amount: float
) -> None:
    with ledger:  # one transaction: committed on success
        ledger.execute(
            "INSERT INTO refunds (key, order_id, amount) VALUES (?, ?, ?)",
            (key, order_id, amount),
        )


if __name__ == "__main__":
    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    orders = json.loads(ORDERS_PATH.read_text())
    ledger = sqlite3.connect(LEDGER_PATH)

    build_server(orders, ledger).run()
