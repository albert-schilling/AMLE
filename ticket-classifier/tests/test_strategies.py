"""The strategy call: a Pydantic AI agent on a scripted fake model."""

import pytest
from helpers import scripted

from ticket_classifier.config import get_settings
from ticket_classifier.llm import strategies
from ticket_classifier.llm.prompts import STRATEGY_SYSTEM_PROMPT
from ticket_classifier.llm.strategies import choose_strategy

RETRIEVE = '{"strategy": "retrieve"}'


def test_returns_the_model_s_strategy(mocker, make_ticket):
    script = scripted(mocker, strategies, RETRIEVE)

    strategy = choose_strategy(make_ticket(text="How long do refunds take?"))

    assert strategy == "retrieve"
    assert script.calls[0].instructions == STRATEGY_SYSTEM_PROMPT
    assert script.prompts[0].endswith("<ticket>\nHow long do refunds take?\n</ticket>")


def test_uses_strategy_model_and_max_tokens(mocker, make_ticket, monkeypatch):
    script = scripted(mocker, strategies, RETRIEVE, RETRIEVE)
    monkeypatch.setenv("MODEL", "main-model")
    choose_strategy(make_ticket())

    monkeypatch.setenv("STRATEGY_MODEL", "strategy-model")
    monkeypatch.setenv("STRATEGY_MAX_TOKENS", "20")
    get_settings.cache_clear()
    choose_strategy(make_ticket())

    assert script.names == ["main-model", "strategy-model"]
    assert script.calls[1].model_settings == {"max_tokens": 20}


@pytest.mark.parametrize("answer", ['{"strategy": "guess"}', "not json"])
def test_invalid_output_falls_back_to_iterative_without_a_retry(
    mocker, make_ticket, answer
):
    script = scripted(mocker, strategies, answer)

    assert choose_strategy(make_ticket()) == "iterative"
    assert len(script.calls) == 1
