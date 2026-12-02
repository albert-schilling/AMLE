"""The runner on the real graph and an in-memory checkpointer; model mocked."""

import anthropic
import pytest
from helpers import HIGH, LOW, REFUND_PASSAGE, REPLY, reply_message
from langgraph.checkpoint.memory import InMemorySaver
from pydantic_ai.exceptions import ModelAPIError

from ticket_classifier.models import EscalatedTicket, ResolvedTicket, initial_state
from ticket_classifier.workflow.checkpoint import thread_config
from ticket_classifier.workflow.graph import build_workflow
from ticket_classifier.workflow.runner import (
    NotPausedError,
    resume_ticket,
    run_all,
    run_ticket,
    to_classified_ticket,
)


@pytest.fixture
def workflow():
    return build_workflow(InMemorySaver())


def test_low_priority_ticket_is_handled_automatically(
    workflow_context, triage, workflow, make_ticket
):
    result = run_ticket(
        workflow, workflow_context, make_ticket(id="T-1", customer_id="1001")
    )

    assert to_classified_ticket(result) == ResolvedTicket(
        ticket_id="T-1",
        customer_id="1001",
        category="billing",
        priority="low",
        reply=REPLY,
    )


def test_result_has_the_reply_with_its_sources(
    workflow_context, triage, reply_api, workflow, make_ticket
):
    reply_api.return_value = reply_message(
        {"text": "Refunds take 5 days.", "cited": [(0, "5 days")]}
    )

    result = run_ticket(workflow, workflow_context, make_ticket(id="T-1"))

    reply = to_classified_ticket(result).reply
    assert [c.citation for c in reply.citations] == [REFUND_PASSAGE.citation]
    assert reply.text.endswith(f"[1] {REFUND_PASSAGE.source}, part 1")


def test_high_priority_ticket_pauses_for_a_human(
    workflow_context, triage, workflow, make_ticket
):
    triage.outcomes["urgent"] = HIGH

    assert (
        run_ticket(workflow, workflow_context, make_ticket(id="T-1", text="urgent"))
        is None
    )

    state = workflow.get_state(thread_config("T-1"))
    assert state.next == ("human_review",)
    request = state.interrupts[0].value
    assert request["ticket"].text == "urgent"
    assert request["customer"].first_name == "Alice"
    assert request["classification"] == HIGH
    assert request["policies"] == [REFUND_PASSAGE]
    assert request["reply"] == REPLY


def test_paused_ticket_stays_paused_on_the_next_run(
    workflow_context, triage, workflow, make_ticket
):
    triage.outcomes["urgent"] = HIGH
    ticket = make_ticket(id="T-1", text="urgent")
    run_ticket(workflow, workflow_context, ticket)

    assert run_ticket(workflow, workflow_context, ticket) is None
    assert triage.call_count == 1


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (
            {"approved": True, "note": "Dana takes it"},
            EscalatedTicket(
                ticket_id="T-1",
                customer_id="1001",
                category="billing",
                priority="high",
                reply=REPLY,
                escalation_reason="Dana takes it",
            ),
        ),
        (
            {"approved": False, "note": "Bot can answer"},
            ResolvedTicket(
                ticket_id="T-1",
                customer_id="1001",
                category="billing",
                priority="high",
                reply=REPLY,
            ),
        ),
    ],
)
def test_resume_finishes_with_the_answer(
    workflow_context, triage, workflow, make_ticket, answer, expected
):
    triage.outcomes["urgent"] = HIGH
    run_ticket(workflow, workflow_context, make_ticket(id="T-1", text="urgent"))

    result = resume_ticket(workflow, workflow_context, "T-1", answer)

    assert to_classified_ticket(result) == expected
    assert workflow.get_state(thread_config("T-1")).next == ()
    assert triage.call_count == 1  # triage did not run again


def test_resume_without_paused_run_raises(workflow_context, triage, workflow):
    with pytest.raises(NotPausedError, match="T-9"):
        resume_ticket(workflow, workflow_context, "T-9", {"approved": True, "note": ""})


def test_finished_ticket_returns_saved_result_without_running(
    workflow_context, triage, workflow, make_ticket
):
    ticket = make_ticket(id="T-1")
    first = run_ticket(workflow, workflow_context, ticket)

    again = run_ticket(workflow, workflow_context, ticket)

    assert again == first
    assert triage.call_count == 1


def test_crashed_run_continues_where_it_stopped(
    workflow_context, triage, reply_api, workflow, make_ticket
):
    triage.outcomes["urgent"] = HIGH
    ticket = make_ticket(id="T-1", text="urgent")
    config = thread_config("T-1")
    # Stop the first run right after triage, before the reply is drafted.
    for values in workflow.stream(
        initial_state(ticket), config, context=workflow_context, stream_mode="values"
    ):
        if values.get("classification"):
            break
    assert workflow.get_state(config).next == ("draft_reply",)

    # Continued at draft_reply, without a second triage call, and paused.
    assert run_ticket(workflow, workflow_context, ticket) is None
    assert triage.call_count == 1
    assert reply_api.call_count == 1


def test_failed_reply_fails_the_ticket_and_the_next_run_only_drafts_again(
    workflow_context, triage, reply_api, workflow, make_ticket
):
    ticket = make_ticket(id="T-1", text="hi")
    reply_api.return_value = reply_message(stop_reason="refusal")

    batch = run_all([ticket], workflow=workflow, context=workflow_context)
    assert batch.failed == ["T-1"]

    reply_api.return_value = reply_message()
    batch = run_all([ticket], workflow=workflow, context=workflow_context)

    assert [c.ticket_id for c in batch.classified] == ["T-1"]
    assert triage.call_count == 1  # triage was saved before the reply failed
    assert reply_api.call_count == 2


def test_run_all_sorts_tickets_into_classified_paused_and_failed(
    workflow_context, triage, workflow, make_ticket
):
    triage.outcomes.update(
        {
            "urgent": HIGH,
            "refused": None,
            "api down": anthropic.APIError("down", request=None, body=None),
            "model api down": ModelAPIError(model_name="claude", message="down"),
        }
    )
    tickets = [
        make_ticket(id="T-1"),
        make_ticket(id="T-2", text="urgent"),
        make_ticket(id="T-3", text="refused"),
        make_ticket(id="T-4", text="api down"),
        make_ticket(id="T-5", text="model api down"),
    ]

    batch = run_all(tickets, workflow=workflow, context=workflow_context)

    assert [r.ticket_id for r in batch.classified] == ["T-1"]
    assert batch.paused == ["T-2"]
    assert batch.failed == ["T-3", "T-4", "T-5"]


def test_failed_triage_is_retried_on_the_next_run(
    workflow_context, triage, workflow, make_ticket
):
    triage.outcomes["flaky"] = None
    ticket = make_ticket(id="T-1", text="flaky")
    assert run_all([ticket], workflow=workflow, context=workflow_context).failed == [
        "T-1"
    ]

    triage.outcomes["flaky"] = LOW
    batch = run_all([ticket], workflow=workflow, context=workflow_context)

    assert [r.ticket_id for r in batch.classified] == ["T-1"]
