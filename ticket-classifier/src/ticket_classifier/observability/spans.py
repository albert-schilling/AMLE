"""The ticket span and what goes on it: ids, labels, counts, scores, citations.

Never ticket, query, passage or reply text.
"""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Literal

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from ..models import (
    Recall,
    Reply,
    Retrieval,
    TicketClassification,
    TicketState,
    ToolUse,
)
from .logs import TICKET_LOG_FIELDS

TicketStatus = Literal["finished", "paused", "failed"]

# A no-op tracer while telemetry is off; becomes real once a provider is set.
tracer = trace.get_tracer(__name__)


@contextmanager
def ticket_span(
    ticket_id: str, run_mode: Literal["run", "resume"], *, thread_id: str
) -> Generator[trace.Span]:
    """One ticket's work: a span with its ids, which its log records get too.
    ``thread_id`` is the ticket's saved thread (``workflow.checkpoint.thread_id``).
    An error leaving the span marks the ticket as failed; the SDK records the
    exception and the error status itself.

    The span name has no ticket id: Tempo turns span names into a metric label.
    """

    fields = {
        "ticket_id": ticket_id,
        "thread_id": thread_id,
    }
    attributes = {**fields, "run_mode": run_mode}

    with tracer.start_as_current_span(
        f"ticket.{run_mode}", attributes=attributes
    ) as span:
        token = TICKET_LOG_FIELDS.set(fields)
        try:
            yield span
        except Exception:
            record_status("failed")
            raise
        finally:
            TICKET_LOG_FIELDS.reset(token)


def record_state(state: TicketState) -> None:
    """Put what the state has so far on the current span: recall, tool calls,
    retrieval, classification, reply and memory write, each once its node has run.

    Memories, tool calls, passages and reply only as ids, names, citations, counts
    and scores: their text, tool arguments and results, the quotes and the search
    queries stay out.
    """
    span = trace.get_current_span()
    if (recalled := state.get("recalled")) is not None:
        record_recall(span, recalled)
    if (tool_use := state.get("tool_use")) is not None:
        record_tool_use(span, tool_use)
    if (retrieval := state.get("retrieval")) is not None:
        record_retrieval(span, retrieval)
    if (classification := state.get("classification")) is not None:
        record_classification(span, classification)
    if (reply := state.get("reply")) is not None:
        record_reply(span, reply)
    if (written := state.get("memory_written")) is not None:
        span.set_attribute("memory.written", written)


def record_recall(span: trace.Span, recalled: Recall) -> None:
    """How many earlier tickets were recalled, and which: ids, never their text."""
    span.set_attributes(
        {
            "memory.recalled": len(recalled.memories),
            "memory.tickets": [memory.ticket_id for memory in recalled.memories],
        }
    )


def record_tool_use(span: trace.Span, tool_use: ToolUse) -> None:
    """Which tools were called, how many failed or were blocked, how many refunds
    wait for approval; never arguments or results."""
    span.set_attributes(
        {
            "tools.calls": len(tool_use.calls),
            "tools.names": [call.name for call in tool_use.calls],
            "tools.errors": tool_use.errors,
            "tools.blocked": tool_use.blocked,
            "refunds.requested": len(tool_use.refund_requests),
        }
    )


def record_retrieval(span: trace.Span, retrieval: Retrieval) -> None:
    """Strategy, attempts and verdict, and the latest result's passages as
    citations."""
    span.set_attribute("knowledge.strategy", retrieval.strategy)
    if retrieval.attempts:
        span.set_attribute("knowledge.attempts", retrieval.attempts)
    if retrieval.ok is not None:
        span.set_attribute("knowledge.retrieval_ok", retrieval.ok)
    result = retrieval.result
    if result is None:
        return
    span.set_attributes(
        {
            "knowledge.passages": len(result.passages),
            "knowledge.dropped": result.dropped,
            "knowledge.sources": [passage.citation for passage in result.passages],
        }
    )
    if result.top_score is not None:
        span.set_attribute("knowledge.top_score", result.top_score)


def record_classification(
    span: trace.Span, classification: TicketClassification
) -> None:
    span.set_attributes(
        {"category": classification.category, "priority": classification.priority}
    )


def record_reply(span: trace.Span, reply: Reply) -> None:
    """Citations as labels and counts; never the reply text or the quotes."""
    span.set_attributes(
        {
            "reply.citations": len(reply.citations),
            "reply.sources": [citation.citation for citation in reply.citations],
            "reply.has_sources": reply.has_sources,
        }
    )


def record_status(status: TicketStatus) -> None:
    """Put the ticket's outcome on its span. A pause is not an error."""
    trace.get_current_span().set_attribute("ticket.status", status)


def record_failure(error: Exception) -> None:
    """Mark the ticket as failed. Only the error type: its text can quote data."""
    error_type = type(error).__name__
    record_status("failed")
    span = trace.get_current_span()
    span.add_event("exception", {"exception.type": error_type})
    span.set_status(Status(StatusCode.ERROR, error_type))


def record_reused(status: TicketStatus) -> None:
    """This run did no work on the ticket: it only read the saved status."""
    record_status(status)
    trace.get_current_span().set_attribute("ticket.reused", True)


def record_pause(node: str) -> None:
    """Mark the ticket's span, and record the moment this run paused at ``node``."""
    record_status("paused")
    trace.get_current_span().add_event("paused", {"node": node})
