"""The reply node alone; the API is faked. Graph runs are in ``test_runner.py``."""

import pytest
from helpers import HIGH, REFUND_PASSAGE, reply_message, retrieved
from langgraph.runtime import Runtime

from ticket_classifier.llm.prompts import REPLY_SYSTEM_PROMPT
from ticket_classifier.models import (
    KnowledgePassage,
    Recall,
    Ticket,
    TicketState,
    ToolUse,
)
from ticket_classifier.nodes import node_draft_reply


def state(ticket: Ticket, *passages: KnowledgePassage) -> TicketState:
    return {
        "ticket": ticket,
        "customer": None,
        "classification": HIGH,
        "recalled": Recall(),
        "tool_use": ToolUse(),
        "retrieval": retrieved(*passages),
    }


def test_sends_the_passages_and_returns_the_reply_with_its_citation(
    reply_api, make_ticket
):
    reply_api.return_value = reply_message(
        {"text": "Refunds take 5 days.", "cited": [(0, "Refunds take 5")]}
    )

    update = node_draft_reply(state(make_ticket(), REFUND_PASSAGE), Runtime())

    kwargs = reply_api.call_args.kwargs
    assert kwargs["system"] == REPLY_SYSTEM_PROMPT
    content = kwargs["messages"][0]["content"]
    assert [block.get("source") for block in content] == [None, "refunds.md#1", None]
    assert update["reply"].citations[0].citation == "refunds.md#1"


def test_without_passages_sends_no_search_results(reply_api, make_ticket):
    update = node_draft_reply(state(make_ticket()), Runtime())

    content = reply_api.call_args.kwargs["messages"][0]["content"]
    assert "search_result" not in [block["type"] for block in content]
    assert not update["reply"].has_sources


@pytest.mark.parametrize(
    ("env", "model"),
    [
        ({"MODEL": "main-model"}, "main-model"),
        ({"MODEL": "main-model", "REPLY_MODEL": "reply-model"}, "reply-model"),
    ],
    ids=["model", "reply model"],
)
def test_uses_reply_model_or_else_model(
    reply_api, make_ticket, monkeypatch, env: dict[str, str], model: str
):
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    node_draft_reply(state(make_ticket()), Runtime())

    assert reply_api.call_args.kwargs["model"] == model


def test_uses_reply_max_tokens(reply_api, make_ticket, monkeypatch):
    monkeypatch.setenv("REPLY_MAX_TOKENS", "321")

    node_draft_reply(state(make_ticket()), Runtime())

    assert reply_api.call_args.kwargs["max_tokens"] == 321
