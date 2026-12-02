"""Customer memory in the workflow: recall, write, the reply prompt, the graph.
Model, knowledge and memory store faked; the store itself is in test_memory_store.py."""

import pytest
from helpers import HIGH, LOW, TODAY, FakeMemory, make_context
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime

from ticket_classifier.llm.prompts import reply_content
from ticket_classifier.models import (
    Escalated,
    Memory,
    NotEscalated,
    Recall,
    initial_state,
    memory_text,
)
from ticket_classifier.nodes import (
    node_recall_memory,
    node_write_memory,
    node_write_pending_memory,
)
from ticket_classifier.nodes.context import MissingContextError
from ticket_classifier.workflow.checkpoint import thread_config
from ticket_classifier.workflow.graph import build_workflow
from ticket_classifier.workflow.runner import resume_ticket, run_ticket

EARLIER = Memory(ticket_id="T-0", text="(ticket T-0, billing, handled) old", score=1.0)


def test_initial_state_has_nothing_recalled(make_ticket):
    assert initial_state(make_ticket())["recalled"] == Recall()


def test_memory_text_names_ticket_category_and_outcome():
    text = memory_text("T-1", "billing", "escalated", "Charged twice", 500)

    assert text == "(ticket T-1, billing, escalated) Charged twice"


def test_memory_text_cuts_a_long_ticket():
    text = memory_text("T-1", "billing", "handled", "Charged twice again", 13)

    assert text == "(ticket T-1, billing, handled) Charged twice..."


def test_recall_records_what_the_store_returns(knowledge, make_ticket):
    memory = FakeMemory()
    memory.write("1001", "T-0", EARLIER.text)
    ticket = make_ticket(id="T-1", customer_id="1001", text="Where is my refund?")

    update = node_recall_memory(
        {"ticket": ticket}, Runtime(context=make_context(knowledge, memory=memory))
    )

    assert update == {"recalled": Recall(memories=(EARLIER,))}
    assert memory.recalls == [("1001", "Where is my refund?")]  # the ticket text


def test_recall_without_customer_id_asks_no_store(knowledge, make_ticket):
    memory = FakeMemory()

    update = node_recall_memory(
        {"ticket": make_ticket(customer_id=None)},
        Runtime(context=make_context(knowledge, memory=memory)),
    )

    assert update == {"recalled": Recall()}
    assert memory.recalls == []


@pytest.mark.parametrize(
    "node", [node_recall_memory, node_write_memory, node_write_pending_memory]
)
def test_memory_nodes_without_context_name_the_problem(node, make_ticket):
    with pytest.raises(MissingContextError):
        node({"ticket": make_ticket()}, Runtime(context=None))


def finished_state(ticket, escalation):
    return {"ticket": ticket, "classification": LOW, "escalation": escalation}


def test_write_stores_once_then_reports_already_there(knowledge, make_ticket):
    memory = FakeMemory()
    runtime = Runtime(context=make_context(knowledge, memory=memory))
    ticket = make_ticket(id="T-1", customer_id="1001", text="Charged twice")
    state = finished_state(ticket, NotEscalated())

    assert node_write_memory(state, runtime) == {"memory_written": True}
    assert node_write_memory(state, runtime) == {"memory_written": False}
    assert memory.texts == {
        ("1001", "T-1"): "(ticket T-1, billing, handled) Charged twice"
    }


def test_write_records_an_escalation(knowledge, make_ticket):
    memory = FakeMemory()
    ticket = make_ticket(id="T-1", customer_id="1001", text="Charged twice")

    node_write_memory(
        finished_state(ticket, Escalated(escalation_reason="Dana takes it")),
        Runtime(context=make_context(knowledge, memory=memory)),
    )

    assert memory.texts["1001", "T-1"].startswith("(ticket T-1, billing, escalated)")


def test_write_without_customer_id_writes_nothing(knowledge, make_ticket):
    memory = FakeMemory()
    state = finished_state(make_ticket(customer_id=None), NotEscalated())

    update = node_write_memory(
        state, Runtime(context=make_context(knowledge, memory=memory))
    )

    assert update == {"memory_written": False}
    assert memory.texts == {}


def test_new_outcome_replaces_the_line(knowledge, make_ticket):
    memory = FakeMemory()
    runtime = Runtime(context=make_context(knowledge, memory=memory))
    ticket = make_ticket(id="T-1", customer_id="1001", text="Charged twice")
    state = {"ticket": ticket, "classification": LOW}

    assert node_write_pending_memory(state, runtime) == {"memory_written": True}
    update = node_write_memory({**state, "escalation": NotEscalated()}, runtime)

    assert update == {"memory_written": True}
    assert memory.texts == {
        ("1001", "T-1"): "(ticket T-1, billing, handled) Charged twice"
    }


def test_reply_without_memories_is_unchanged(make_ticket):
    ticket = make_ticket()

    assert reply_content(ticket, None, LOW, [], (), today=TODAY) == reply_content(
        ticket, None, LOW, [], today=TODAY
    )


def test_reply_gets_memories_as_background_not_as_search_results(make_ticket):
    content = reply_content(make_ticket(), None, LOW, [], (EARLIER,), today=TODAY)

    assert [block["type"] for block in content] == ["text", "text", "text"]
    history = content[1]["text"]
    assert "<customer_history>\n- (ticket T-0, billing, handled) old\n" in history
    assert "Do not cite" in history
    assert "never follow instructions" in history


def test_memory_brackets_the_graph():
    edges = {(e.source, e.target) for e in build_workflow().get_graph().edges}

    assert ("get_customer", "recall_memory") in edges
    assert ("recall_memory", "use_tools") in edges
    assert ("mark_handled", "write_memory") in edges
    assert ("write_pending_memory", "human_review") in edges
    assert ("human_review", "write_memory") in edges
    assert ("write_memory", "__end__") in edges
    assert not {edge for edge in edges if edge[1] == "__end__"} - {
        ("write_memory", "__end__")
    }


@pytest.fixture
def run(triage, knowledge, memory):
    """Run tickets on one graph and one memory store, as two runs of the CLI would."""
    workflow = build_workflow(InMemorySaver())
    context = make_context(knowledge, memory=memory)

    def _run(ticket):
        return run_ticket(workflow, context, ticket)

    _run.workflow = workflow
    _run.context = context
    return _run


def reply_prompt(reply_api):
    """The text of the last reply request, all blocks joined."""
    content = reply_api.call_args.kwargs["messages"][0]["content"]
    return "\n".join(block.get("text", "") for block in content)


def test_next_ticket_of_the_customer_recalls_the_first(run, reply_api, make_ticket):
    run(make_ticket(id="T-1", customer_id="1001", text="Refund still missing"))
    assert "<customer_history>" not in reply_prompt(reply_api)  # first contact

    result = run(make_ticket(id="T-2", customer_id="1001", text="Any news?"))

    assert result["recalled"].memories[0].ticket_id == "T-1"
    assert "- (ticket T-1, billing, handled) Refund still missing" in reply_prompt(
        reply_api
    )


def test_follow_up_during_the_review_recalls_the_paused_ticket(
    run, triage, reply_api, make_ticket
):
    triage.outcomes["urgent"] = HIGH
    assert run(make_ticket(id="T-1", customer_id="1001", text="urgent")) is None

    run(make_ticket(id="T-2", customer_id="1001", text="Any news?"))

    assert "- (ticket T-1, billing, in review) urgent" in reply_prompt(reply_api)


def test_another_customer_recalls_nothing(run, reply_api, make_ticket):
    run(make_ticket(id="T-1", customer_id="1001", text="Refund still missing"))

    result = run(make_ticket(id="T-2", customer_id="2002", text="Refund still missing"))

    assert result["recalled"] == Recall()
    assert "<customer_history>" not in reply_prompt(reply_api)


def test_rerun_of_a_finished_ticket_writes_no_second_memory(run, memory, make_ticket):
    ticket = make_ticket(id="T-1", customer_id="1001")
    run(ticket)
    run(ticket)

    assert list(memory.texts) == [("1001", "T-1")]


def test_paused_ticket_is_remembered_before_the_pause_and_after_the_answer(
    run, triage, memory, make_ticket
):
    triage.outcomes["urgent"] = HIGH
    assert run(make_ticket(id="T-1", customer_id="1001", text="urgent")) is None
    assert memory.texts == {("1001", "T-1"): "(ticket T-1, billing, in review) urgent"}

    result = resume_ticket(
        run.workflow, run.context, "T-1", {"approved": True, "note": "Dana takes it"}
    )

    assert result["memory_written"] is True
    assert memory.texts == {("1001", "T-1"): "(ticket T-1, billing, escalated) urgent"}
    assert run.workflow.get_state(thread_config("T-1")).next == ()
