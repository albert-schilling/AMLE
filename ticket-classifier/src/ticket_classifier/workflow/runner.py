"""Run tickets through the workflow: one thread per ticket, every run streamed."""

from dataclasses import dataclass, field
from typing import cast

from anthropic import APIError
from langgraph.graph import END
from langgraph.types import Command, StateSnapshot

from ..llm import ReplyError, TriageError
from ..models import (
    ClassifiedTicket,
    Escalated,
    EscalatedTicket,
    HumanAnswer,
    ResolvedTicket,
    Ticket,
    TicketState,
    initial_state,
)
from ..nodes import WorkflowContext
from ..observability import (
    get_loggers,
    log_event,
    record_failure,
    record_pause,
    record_reused,
    record_state,
    record_status,
    ticket_span,
)
from .checkpoint import run_status, thread_config, thread_id
from .graph import Workflow

logger, safe_log = get_loggers(__name__)


@dataclass
class BatchResult:
    classified: list[ClassifiedTicket] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)  # ticket ids
    paused: list[str] = field(default_factory=list)  # ticket ids waiting for a human


class NotPausedError(LookupError):
    """There is no paused run for this ticket id."""


def run_all(
    tickets: list[Ticket], *, workflow: Workflow, context: WorkflowContext
) -> BatchResult:
    """Run every ticket; a failing ticket is recorded and skipped."""
    batch = BatchResult()
    for ticket in tickets:
        with ticket_span(ticket.id, "run", thread_id=thread_id(ticket.id)):
            try:
                result = run_ticket(workflow, context, ticket)
            except (APIError, TriageError, ReplyError) as error:
                batch.failed.append(ticket.id)
                safe_log.error("Ticket %s failed: %s", ticket.id, type(error).__name__)
                logger.error("Ticket %s error detail: %s", ticket.id, error)
                record_failure(error)
                continue

            if result is None:
                batch.paused.append(ticket.id)
                continue
            classification = result["classification"]
            safe_log.info("Ticket %s done, result=%s", ticket.id, classification)
            batch.classified.append(to_classified_ticket(result))
    return batch


def run_ticket(
    workflow: Workflow, context: WorkflowContext, ticket: Ticket
) -> TicketState | None:
    """Run one ticket and return its final state; None while it waits for a human.

    A paused run stays paused until ``resume_ticket`` answers it, an unfinished run
    continues where it stopped, a finished run returns its saved state.
    """
    saved = workflow.get_state(thread_config(ticket.id))

    record_state(state_values(saved))  # a paused or finished run has them already

    match run_status(saved):
        case "paused":
            record_reused("paused")
            safe_log.info("Ticket %s is still waiting for a human answer", ticket.id)
            return None
        case "unfinished":
            # None as input continues the saved run; a state would start a new one.
            safe_log.info("Continuing unfinished run of ticket %s", ticket.id)
            return run_thread(workflow, None, ticket.id, context)
        case "finished":
            record_reused("finished")
            safe_log.info(
                "Ticket %s already finished, using the saved result", ticket.id
            )
            return state_values(saved)
        case "new":
            safe_log.info("Starting run of ticket %s", ticket.id)

            return run_thread(workflow, initial_state(ticket), ticket.id, context)


def resume_ticket(
    workflow: Workflow, context: WorkflowContext, ticket_id: str, answer: HumanAnswer
) -> TicketState | None:
    """Answer a paused run; ``answer`` becomes the return value of ``interrupt()``.

    Raises ``NotPausedError`` if the ticket has no paused run.
    """
    require_paused(workflow, ticket_id)
    safe_log.info("Resuming ticket %s", ticket_id)
    logger.info("Ticket %s resume answer: %r", ticket_id, answer)

    return run_thread(workflow, Command(resume=answer), ticket_id, context)


def require_paused(workflow: Workflow, ticket_id: str) -> None:
    """Raises ``NotPausedError`` if the ticket has no paused run."""
    if run_status(workflow.get_state(thread_config(ticket_id))) != "paused":
        raise NotPausedError(f"Ticket {ticket_id} has no paused run")


def run_thread(
    workflow: Workflow,
    run_input: TicketState | Command[str] | None,
    ticket_id: str,
    context: WorkflowContext,
) -> TicketState | None:
    """Every run goes through here: stream it, log and trace each node update.

    Returns the final state, or None if the run paused for a human.
    """
    config = thread_config(ticket_id)
    # "sync" saves each checkpoint before the next step starts, so a killed run
    # can continue. "custom" carries events that nodes emit while they work.
    # version "v2": each part is a typed dict with its stream mode in "type".

    stream = workflow.stream(
        run_input,
        config,
        context=context,
        stream_mode=["updates", "custom"],
        durability="sync",
        version="v2",
    )

    for part in stream:
        if part["type"] == "custom":
            logger.info("[custom] %s", part["data"])
        elif part["type"] == "updates":
            logger.debug("[updates] %s", part["data"])

            for node_name, update in part["data"].items():
                if node_name != "__interrupt__":  # the pause is read from the state
                    log_event(ticket_id, node_name, "updated", update)

    state = workflow.get_state(config)

    record_state(state_values(state))

    if state.interrupts:
        requests = [item.value for item in state.interrupts]
        safe_log.info("Ticket %s needs a human at %s", ticket_id, state.next[0])
        logger.info("Ticket %s review request: %s", ticket_id, requests)
        log_event(ticket_id, state.next[0], "paused", {"requests": requests})
        record_pause(state.next[0])
        return None
    record_status("finished")

    values = state_values(state)
    log_event(ticket_id, END, "finished", values)

    return values


def state_values(snapshot: StateSnapshot) -> TicketState:
    """The saved state of a run. LangGraph types it as a plain dict; our graph's state
    schema is ``TicketState``, and the checkpointer loads only its types."""
    return cast(TicketState, snapshot.values)


def to_classified_ticket(result: TicketState) -> ClassifiedTicket:
    """Turn the final state into a resolved or an escalated ticket."""
    classification = result["classification"]
    escalation = result["escalation"]
    ticket_id = result["ticket"].id
    customer_id = result["customer"].id if result["customer"] else None
    reply = result["reply"]
    if isinstance(escalation, Escalated):
        return EscalatedTicket(
            ticket_id=ticket_id,
            customer_id=customer_id,
            category=classification.category,
            priority=classification.priority,
            reply=reply,
            escalation_reason=escalation.escalation_reason,
        )
    return ResolvedTicket(
        ticket_id=ticket_id,
        customer_id=customer_id,
        category=classification.category,
        priority=classification.priority,
        reply=reply,
    )
