"""The MCP client against a server in this process: no subprocess, no network."""

from contextlib import asynccontextmanager
from datetime import timedelta

import anyio
import pytest
from helpers import in_memory_connect
from mcp.server.fastmcp import FastMCP

from ticket_classifier.config import Settings
from ticket_classifier.tools import NoTools, ToolServerUnavailableError, open_tools
from ticket_classifier.tools.session import open_session

server = FastMCP("test-orders")


@server.tool()
def get_order_status(order_id: str) -> dict:
    """Status of one order."""
    if order_id == "ORD-500":
        raise RuntimeError("order database down")
    if order_id != "ORD-1":
        return {"found": False, "order_id": order_id}
    return {"found": True, "order_id": order_id, "status": "in_transit"}


@server.tool()
def count_orders(customer_id: str) -> int:
    """How many orders the customer has."""
    return 2


@server.tool()
async def slow_lookup() -> str:
    """Answers after the client gave up."""
    await anyio.sleep(1)
    return "too late"


@pytest.fixture
def order_tools():
    with open_session(in_memory_connect(server, timedelta(seconds=0.2))) as opened:
        yield opened


def test_tools_are_offered_in_the_anthropic_shape(order_tools):
    schemas = order_tools.schemas()

    (order_status,) = [t for t in schemas if t["name"] == "get_order_status"]

    assert order_status["description"] == "Status of one order."
    assert order_status["input_schema"]["properties"]["order_id"]["type"] == "string"
    assert order_status["input_schema"]["required"] == ["order_id"]
    assert set(order_status) == {"name", "description", "input_schema"}


def test_call_returns_the_tool_result(order_tools):
    call = order_tools.call("get_order_status", {"order_id": "ORD-1"})

    assert call.result == {"found": True, "order_id": "ORD-1", "status": "in_transit"}
    assert call.error is None


def test_unknown_order_is_data_not_an_error(order_tools):
    call = order_tools.call("get_order_status", {"order_id": "ORD-404"})

    assert call.result == {"found": False, "order_id": "ORD-404"}


def test_a_result_that_is_no_object_is_wrapped(order_tools):
    call = order_tools.call("count_orders", {"customer_id": "1001"})

    assert call.result == {"result": 2}


def test_a_raising_tool_comes_back_as_error(order_tools):
    call = order_tools.call("get_order_status", {"order_id": "ORD-500"})

    assert call.result is None
    assert "order database down" in call.error


def test_invalid_arguments_come_back_as_error(order_tools):
    assert order_tools.call("get_order_status", {}).error is not None


def test_unknown_tool_is_an_error_without_asking_the_server(order_tools):
    call = order_tools.call("delete_everything", {})

    assert call.error == "Unknown tool: delete_everything"


def test_a_tool_that_answers_too_late_is_an_error(order_tools):
    call = order_tools.call("slow_lookup", {})

    assert "Timed out" in call.error
    # The session survives a timeout: the next call works.
    assert (
        order_tools.call("get_order_status", {"order_id": "ORD-1"}).result is not None
    )


def test_a_server_that_does_not_start_names_the_problem():
    @asynccontextmanager
    async def broken():
        raise OSError("no such command")
        yield

    with pytest.raises(ToolServerUnavailableError, match="OSError: no such command"):
        with open_session(broken):
            pass


def test_errors_of_the_caller_pass_through_unchanged():
    with pytest.raises(OSError, match="disk full"):
        with open_session(in_memory_connect(server, timedelta(seconds=1))):
            raise OSError("disk full")


def test_without_server_command_there_are_no_tools():
    with open_tools(Settings(mcp_server_command=None)) as tools:
        assert isinstance(tools, NoTools)
        assert tools.schemas() == []
