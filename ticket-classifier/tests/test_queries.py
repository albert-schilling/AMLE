"""The search query call: a Pydantic AI agent on a scripted fake model."""

import pytest
from helpers import WEAK_PASSAGE, retrieved, scripted

from ticket_classifier.config import get_settings
from ticket_classifier.llm import queries
from ticket_classifier.llm.prompts import QUERY_SYSTEM_PROMPT, REWORD_SYSTEM_PROMPT
from ticket_classifier.llm.queries import write_query
from ticket_classifier.models import Retrieval

QUERY = '{"query": " refund double charge "}'


def test_first_query_uses_the_opening_prompt(mocker, make_ticket):
    script = scripted(mocker, queries, QUERY)

    query = write_query(make_ticket(text="Charged twice!"), Retrieval())

    assert query == "refund double charge"
    assert script.calls[0].instructions == QUERY_SYSTEM_PROMPT
    assert script.prompts[0].endswith("<ticket>\nCharged twice!\n</ticket>")


def test_reword_shows_what_failed(mocker, make_ticket):
    script = scripted(mocker, queries, QUERY)
    failed = retrieved(weak=[WEAK_PASSAGE], queries=["charged twice"]).judged(False)

    write_query(make_ticket(), failed)

    prompt = script.prompts[0]
    assert script.calls[0].instructions == REWORD_SYSTEM_PROMPT
    assert "<tried_queries>\n- charged twice\n</tried_queries>" in prompt
    assert WEAK_PASSAGE.text in prompt
    assert prompt.index("</policies>") < prompt.index("<ticket>")  # ticket last


def test_uses_query_model_or_else_model(mocker, make_ticket, monkeypatch):
    script = scripted(mocker, queries, QUERY, QUERY)
    monkeypatch.setenv("MODEL", "main-model")
    write_query(make_ticket(), Retrieval())

    monkeypatch.setenv("QUERY_MODEL", "query-model")
    get_settings.cache_clear()
    write_query(make_ticket(), Retrieval())

    assert script.names == ["main-model", "query-model"]


def test_uses_query_max_tokens(mocker, make_ticket, monkeypatch):
    script = scripted(mocker, queries, QUERY)
    monkeypatch.setenv("QUERY_MAX_TOKENS", "50")

    write_query(make_ticket(), Retrieval())

    assert script.calls[0].model_settings == {"max_tokens": 50}


@pytest.mark.parametrize("answer", ['{"query": "  "}', "not json"])
def test_no_usable_query_falls_back_to_the_ticket_text(mocker, make_ticket, answer):
    script = scripted(mocker, queries, answer)

    query = write_query(make_ticket(text="Charged twice!"), Retrieval())

    assert query == "Charged twice!"
    assert len(script.calls) == 1
