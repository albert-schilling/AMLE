"""The strategy call: a Pydantic AI agent on a scripted fake model."""

import pytest
from helpers import scripted
from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models.function import AgentInfo, FunctionModel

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


@pytest.mark.parametrize(
    ("env", "model"),
    [
        ({"MODEL": "main-model"}, "main-model"),
        ({"MODEL": "main-model", "STRATEGY_MODEL": "strategy-model"}, "strategy-model"),
    ],
    ids=["model", "strategy model"],
)
def test_uses_strategy_model_or_else_model(
    mocker, make_ticket, monkeypatch, env: dict[str, str], model: str
):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    script = scripted(mocker, strategies, RETRIEVE)

    choose_strategy(make_ticket())

    assert script.names == [model]


def test_uses_strategy_max_tokens(mocker, make_ticket, monkeypatch):
    monkeypatch.setenv("STRATEGY_MAX_TOKENS", "20")
    script = scripted(mocker, strategies, RETRIEVE)

    choose_strategy(make_ticket())

    assert script.calls[0].model_settings == {"max_tokens": 20}


@pytest.mark.parametrize("answer", ['{"strategy": "guess"}', "not json"])
def test_invalid_output_falls_back_to_iterative_without_a_retry(
    mocker, make_ticket, answer
):
    script = scripted(mocker, strategies, answer)

    assert choose_strategy(make_ticket()) == "iterative"
    assert len(script.calls) == 1


def down(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    raise ModelAPIError(model_name="claude", message="down")


def test_an_api_error_is_raised(mocker, make_ticket):
    mocker.patch.object(strategies, "anthropic_model", lambda name: FunctionModel(down))

    with pytest.raises(ModelAPIError):
        choose_strategy(make_ticket())
