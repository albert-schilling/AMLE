"""Stand-in for the order system of another team: an MCP server with two tools.

A separate program, not part of the ``ticket_classifier`` package: the classifier
reaches it only over the Model Context Protocol, as it would a server written by
another team in another language. Started by the classifier over stdio when
``MCP_SERVER_COMMAND`` is set; to start it by hand:

    uv run python services/order_status_server.py

The type hints are the tools' schemas. ``issue_refund`` moves (mock) money: it pays
each refund at most once, kept in a ledger. Whether a refund is allowed is not its
job; the classifier's refund guard decides that before calling it.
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
    key TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    amount REAL NOT NULL,
    refunded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""


def refund_key(order_id: str, amount: float) -> str:
    """One refund: this order, this amount to the cent. Asked again, the same key."""
    return f"{order_id}:{amount:.2f}"


def build_server(
    orders: dict[str, dict[str, JsonValue]], ledger: sqlite3.Connection
) -> FastMCP:
    """The order server on the orders and the refund ledger given."""
    ledger.execute(LEDGER_SCHEMA)
    server = FastMCP("orders")

    @server.tool()
    def get_order_status(order_id: str) -> dict[str, JsonValue]:
        """Status of one order by its id, e.g. "ORD-1042": status, carrier, tracking
        number, estimated delivery, the customer id and the amount paid in euros.
        An unknown id returns {"found": false, "order_id": ...}: say so, never
        invent a status."""
        record = orders.get(order_id)
        if record is None:
            return {"found": False, "order_id": order_id}
        return {"found": True, "order_id": order_id, **record}

    @server.tool()
    def issue_refund(order_id: str, amount: float) -> dict[str, JsonValue]:
        """Refund an amount in euros for an order, e.g. "ORD-1042", 12.5. Call it
        only when the ticket asks for money back for an order it names; take the
        amount from the ticket or the order, never guess one. A refund may wait
        for a person's approval. Paid at most once: the same order and amount
        again returns status "skipped"."""
        record = orders.get(order_id)
        if record is None:
            return {"found": False, "order_id": order_id}
        paid = float(str(record["amount_paid"]))
        (refunded,) = ledger.execute(
            "SELECT coalesce(sum(amount), 0) FROM refunds WHERE order_id = ?",
            (order_id,),
        ).fetchone()
        key = refund_key(order_id, amount)
        already = ledger.execute("SELECT 1 FROM refunds WHERE key = ?", (key,))
        if already.fetchone() is not None:
            return {"status": "skipped", "order_id": order_id, "amount": amount}
        if amount <= 0 or refunded + amount > paid:
            raise ValueError(
                f"refund of {amount:.2f} is more than is left of {paid:.2f}"
            )

        with ledger:  # one transaction: committed on success
            ledger.execute(
                "INSERT INTO refunds (key, order_id, amount) VALUES (?, ?, ?)",
                (key, order_id, amount),
            )
        return {"status": "refunded", "order_id": order_id, "amount": amount}

    return server


if __name__ == "__main__":
    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    build_server(
        json.loads(ORDERS_PATH.read_text()), sqlite3.connect(LEDGER_PATH)
    ).run()
