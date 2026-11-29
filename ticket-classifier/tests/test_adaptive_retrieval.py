"""How hard to search: the strategy node, its router and the paths through the graph.
Model and knowledge faked."""

import pytest
from helpers import (
    REFUND_PASSAGE,
    WEAK_PASSAGE,
    ScriptedQueries,
    always,
    make_context,
    retrieved,
)
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime

from ticket_classifier.config import get_settings
from ticket_classifier.models import Retrieval, initial_state
from ticket_classifier.nodes import node_choose_strategy, route_by_strategy
from ticket_classifier.nodes.names import (
    CRITIQUE_RETRIEVAL,
    FORMULATE_QUERY,
    RETRIEVE_KNOWLEDGE,
)
from ticket_classifier.workflow.checkpoint import thread_config
from ticket_classifier.workflow.context import MissingContextError
from ticket_classifier.workflow.graph import build_workflow

LOOP_NODES = {FORMULATE_QUERY, RETRIEVE_KNOWLEDGE, CRITIQUE_RETRIEVAL}


def test_node_records_the_strategy_and_reports_the_call(knowledge, make_ticket):
    events = []
    context = make_context(knowledge, choose_strategy=always("direct"))

    update = node_choose_strategy(
        {"ticket": make_ticket(id="T-1"), "retrieval": Retrieval()},
        Runtime(context=context, stream_writer=events.append),
    )

    assert update == {"retrieval": Retrieval(strategy="direct")}
    assert events == [
        {
            "event": "choosing retrieval strategy",
            "ticket_id": "T-1",
            "model": get_settings().model,
        }
    ]


def test_node_without_context_names_the_problem(make_ticket):
    with pytest.raises(MissingContextError):
        node_choose_strategy(
            {"ticket": make_ticket(), "retrieval": Retrieval()}, Runtime(context=None)
        )


@pytest.mark.parametrize("strategy", ["direct", "retrieve", "iterative"])
def test_router_returns_the_strategy(strategy):
    state = {"retrieval": Retrieval(strategy=strategy)}

    assert route_by_strategy(state) == strategy


def test_router_without_a_choice_searches_iteratively():
    assert route_by_strategy({"retrieval": Retrieval()}) == "iterative"


def test_router_edges_lead_to_triage_or_into_the_loop():
    edges = {(e.source, e.target): e.data for e in build_workflow().get_graph().edges}

    assert edges[("choose_strategy", "triage")] == "direct"
    # retrieve and iterative share one drawn edge; the run tests below tell them apart.
    assert ("choose_strategy", "formulate_query") in edges


@pytest.fixture
def run_with(model, knowledge, make_ticket):
    """Run one ticket with a strategy and scripted queries; returns the nodes that
    ran and the saved state."""

    def run(strategy, write_query):
        workflow = build_workflow(InMemorySaver())
        context = make_context(knowledge, write_query, always(strategy))
        chunks = workflow.stream(
            initial_state(make_ticket(id="T-1")),
            thread_config("T-1"),
            context=context,
            stream_mode="updates",
        )
        nodes = {node for chunk in chunks for node in chunk}
        return nodes, workflow.get_state(thread_config("T-1")).values

    return run


def test_direct_ticket_skips_query_search_and_critique(run_with, knowledge):
    write_query = ScriptedQueries()

    nodes, saved = run_with("direct", write_query)

    assert not nodes & LOOP_NODES
    assert write_query.calls == []
    assert knowledge.queries == []
    assert saved["retrieval"] == Retrieval(strategy="direct")
    assert not saved["reply"].has_sources


def test_retrieve_ticket_searches_once_even_when_weak(run_with, knowledge):
    knowledge.passages = [WEAK_PASSAGE]
    knowledge.by_query = {"refund": [REFUND_PASSAGE]}  # a reword would find it

    _, saved = run_with("retrieve", ScriptedQueries("so angry", "refund"))

    assert saved["retrieval"].queries == ("so angry",)
    assert saved["retrieval"].ok is False
    assert len(knowledge.queries) == 1


def test_iterative_ticket_rewords_a_weak_search(run_with, knowledge):
    knowledge.passages = [WEAK_PASSAGE]
    knowledge.by_query = {"refund": [REFUND_PASSAGE]}

    _, saved = run_with("iterative", ScriptedQueries("so angry", "refund"))

    assert saved["retrieval"].queries == ("so angry", "refund")
    assert saved["retrieval"].ok is True


def test_weak_retrieve_result_cannot_be_reworded():
    weak = retrieved(weak=[WEAK_PASSAGE]).judged(False)

    assert not Retrieval(
        strategy="retrieve", queries=weak.queries, result=weak.result, ok=False
    ).can_reword(max_attempts=3)
    assert weak.can_reword(max_attempts=3)  # iterative, unchanged
