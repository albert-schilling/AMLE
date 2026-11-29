"""The strategy call; the Anthropic client is mocked."""

import pytest
from pydantic import ValidationError

from ticket_classifier.config import get_settings
from ticket_classifier.llm.prompts import STRATEGY_SYSTEM_PROMPT
from ticket_classifier.llm.strategies import choose_strategy
from ticket_classifier.models import StrategyChoice


@pytest.fixture
def parse(mocker):
    """The mocked ``messages.parse``; answers ``retrieve``."""
    client = mocker.patch("ticket_classifier.llm.strategies.get_client").return_value
    client.messages.parse.return_value = mocker.Mock(
        parsed_output=StrategyChoice(strategy="retrieve"), stop_reason="end_turn"
    )
    return client.messages.parse


def test_returns_the_model_s_strategy(parse, make_ticket):
    strategy = choose_strategy(make_ticket(text="How long do refunds take?"))

    assert strategy == "retrieve"
    kwargs = parse.call_args.kwargs
    assert kwargs["system"] == STRATEGY_SYSTEM_PROMPT
    assert kwargs["output_format"] is StrategyChoice
    assert kwargs["messages"][0]["content"].endswith(
        "<ticket>\nHow long do refunds take?\n</ticket>"
    )


def test_uses_strategy_model_and_max_tokens(parse, make_ticket, monkeypatch):
    monkeypatch.setenv("MODEL", "main-model")
    choose_strategy(make_ticket())
    monkeypatch.setenv("STRATEGY_MODEL", "strategy-model")
    monkeypatch.setenv("STRATEGY_MAX_TOKENS", "20")
    get_settings.cache_clear()
    choose_strategy(make_ticket())

    first, second = parse.call_args_list
    assert first.kwargs["model"] == "main-model"
    assert second.kwargs["model"] == "strategy-model"
    assert second.kwargs["max_tokens"] == 20


def test_no_answer_falls_back_to_iterative(parse, make_ticket, mocker):
    parse.return_value = mocker.Mock(parsed_output=None, stop_reason="refusal")

    assert choose_strategy(make_ticket()) == "iterative"


def test_invalid_output_falls_back_to_iterative(parse, make_ticket):
    with pytest.raises(ValidationError) as caught:
        StrategyChoice.model_validate_json('{"strategy": "guess"}')
    parse.side_effect = caught.value

    assert choose_strategy(make_ticket()) == "iterative"
