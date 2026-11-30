"""Stand-in for the order system of another team: an MCP server with one tool.

A separate program, not part of the ``ticket_classifier`` package: the classifier
reaches it only over the Model Context Protocol, as it would a server written by
another team in another language. Started by the classifier over stdio when
``MCP_SERVER_COMMAND`` is set; to start it by hand:

    uv run python services/order_status_server.py

The type hints are the tool's schema: ``order_id: str`` becomes a required string.
"""

import json
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from pydantic import JsonValue

ORDERS_PATH = Path(__file__).parent.parent / "fixtures" / "orders.json"

mcp = FastMCP("orders")


@mcp.tool()
def get_order_status(order_id: str) -> dict[str, JsonValue]:
    """Shipping status of one order by its id, e.g. "ORD-1042": status, carrier,
    tracking number and estimated delivery. An unknown id returns
    {"found": false, "order_id": ...}: say so, never invent a status."""

    orders: dict[str, dict[str, JsonValue]] = json.loads(ORDERS_PATH.read_text())
    record = orders.get(order_id)

    if record is None:
        return {"found": False, "order_id": order_id}
    return {"found": True, "order_id": order_id, **record}


if __name__ == "__main__":
    mcp.run()
