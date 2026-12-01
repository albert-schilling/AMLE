"""Our MCP server, reached by our own client over the in-memory transport: a stub
knowledge base, no subprocess, no network, no model."""

from datetime import timedelta
from pathlib import Path

import anyio
import pytest
from helpers import REFUND_PASSAGE, FakeKnowledge, in_memory_connect

from ticket_classifier.cli.main import main
from ticket_classifier.models import (
    CustomerLookup,
    KnowledgePassage,
    PolicySearchResult,
)
from ticket_classifier.storage import get_customer
from ticket_classifier.tools import build_server
from ticket_classifier.tools.session import open_session

SHIPPING_PASSAGE = KnowledgePassage(
    source="shipping.md", ordinal=1, text="Express takes 1 to 2 days.", score=0.7
)
FIXTURES = Path(__file__).parent.parent / "fixtures"


@pytest.fixture
def knowledge():
    return FakeKnowledge([REFUND_PASSAGE, SHIPPING_PASSAGE])


@pytest.fixture
def client(knowledge, customers_file):
    server = build_server(knowledge)
    with open_session(in_memory_connect(server, timedelta(seconds=5))) as tools:
        yield tools


def schema(client, name):
    (tool,) = [tool for tool in client.schemas() if tool["name"] == name]
    return tool["input_schema"]


def test_both_tools_are_published(client):
    assert client.names == {"search_policy", "look_up_customer"}


def test_the_schemas_come_from_the_type_hints(client):
    search = schema(client, "search_policy")
    assert search["required"] == ["query"]
    assert search["properties"]["query"]["type"] == "string"
    k = search["properties"]["k"]
    assert k["type"] == "integer"
    assert (k["default"], k["minimum"], k["maximum"]) == (3, 1, 10)

    lookup = schema(client, "look_up_customer")
    assert lookup["required"] == ["customer_id"]
    assert lookup["properties"]["customer_id"]["type"] == "string"


def test_the_output_schemas_are_the_public_models(knowledge):
    tools = anyio.run(build_server(knowledge).list_tools)
    output = {tool.name: tool.outputSchema for tool in tools}

    assert output["search_policy"] == PolicySearchResult.model_json_schema()
    assert output["look_up_customer"] == CustomerLookup.model_json_schema()
    # Not the workflow's internal model: its notes stay private.
    assert "checkpoints" not in str(output)


def test_search_returns_the_scored_passages(client, knowledge):
    call = client.call("search_policy", {"query": "refund time", "k": 2})

    assert call.error is None
    assert call.result == {
        "passages": [
            {
                "source": passage.source,
                "ordinal": passage.ordinal,
                "text": passage.text,
                "score": passage.score,
            }
            for passage in [REFUND_PASSAGE, SHIPPING_PASSAGE]
        ]
    }
    assert knowledge.queries == [("refund time", 2)]


def test_search_uses_three_passages_by_default(client, knowledge):
    client.call("search_policy", {"query": "refund time"})

    assert knowledge.queries == [("refund time", 3)]


@pytest.mark.parametrize("k", [0, 11])
def test_k_out_of_bounds_is_an_error_not_a_search(client, knowledge, k):
    call = client.call("search_policy", {"query": "refund time", "k": k})

    assert call.error is not None
    assert knowledge.queries == []


def test_look_up_customer_finds_a_known_id(client):
    call = client.call("look_up_customer", {"customer_id": "1001"})

    assert call.result is not None
    assert call.result["found"] is True
    assert call.result["customer"]["email"] == "alice@example.com"


def test_unknown_customer_is_data_not_an_error(client):
    call = client.call("look_up_customer", {"customer_id": "9999"})

    assert call.error is None
    assert call.result == {"found": False, "customer_id": "9999", "customer": None}


def test_served_lookup_equals_the_one_the_workflow_uses(monkeypatch, knowledge):
    monkeypatch.setenv("CUSTOMERS_PATH", str(FIXTURES / "customers.json"))
    server = build_server(knowledge)

    with open_session(in_memory_connect(server, timedelta(seconds=5))) as tools:
        for customer_id in ["1001", "1002", "1003"]:
            served = tools.call("look_up_customer", {"customer_id": customer_id})
            native = get_customer(customer_id)

            assert native is not None
            assert served.result is not None
            assert served.result["customer"] == native.model_dump(mode="json")


def test_mcp_serve_without_database_exits_with_2(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert main(["mcp-serve"]) == 2
