"""The ticket commands: run the workflow over tickets, answer a paused one."""

from collections.abc import Generator
from contextlib import contextmanager

from ..config import Settings
from ..knowledge import fastembed_embedder, open_knowledge_base
from ..llm import choose_strategy, write_query
from ..memory import open_memory_store
from ..models import ClassifiedTicket, HumanAnswer, Ticket
from ..nodes import WorkflowContext
from ..observability import get_loggers, ticket_span
from ..storage import merge_results, save_results
from ..tools import open_tools
from ..workflow import (
    BatchResult,
    build_workflow,
    open_checkpointer,
    require_paused,
    resume_ticket,
    run_all,
    thread_id,
    to_classified_ticket,
    write_mermaid,
)

logger, safe_log = get_loggers(__name__)


class MissingApiKeyError(RuntimeError):
    """``run`` needs ``ANTHROPIC_API_KEY`` for triage, and it is not set."""


@contextmanager
def open_workflow_context(
    settings: Settings, *, require_index: bool
) -> Generator[WorkflowContext]:
    """Knowledge base, memory store, tools and model calls for a run, open while
    it lasts.

    The embedding model is loaded once, for both stores. The MCP server, if
    configured, is started once here.
    """
    embedder = fastembed_embedder()

    with open_knowledge_base(settings, embedder) as knowledge:
        if require_index:
            knowledge.require_index()
        with (
            open_memory_store(settings, embedder) as memory,
            open_tools(settings) as tools,
        ):
            yield WorkflowContext(
                knowledge=knowledge,
                memory=memory,
                tools=tools,
                write_query=write_query,
                choose_strategy=choose_strategy,
            )


def run(tickets: list[Ticket], settings: Settings) -> BatchResult:
    """Classify all tickets and save the results; high-priority ones stay paused.

    Fails before the first ticket, so no API call is made, if the API key is not set
    (``MissingApiKeyError``) or the knowledge base is not ready: database not set or
    down, model not downloaded, index not built, or the configured MCP server does
    not start (``ToolServerUnavailableError``).
    """
    if settings.anthropic_api_key is None:
        raise MissingApiKeyError("ANTHROPIC_API_KEY is not set; run needs it")

    with open_workflow_context(settings, require_index=True) as context:
        with open_checkpointer(settings.checkpoint_path) as checkpointer:
            workflow = build_workflow(checkpointer)
            write_mermaid(workflow, settings.graph_path)
            batch = run_all(tickets, workflow=workflow, context=context)

    save_results(batch.classified, settings.results_path)
    safe_log.info(
        "Of %d tickets: %d classified, %d paused, %d failed.",
        len(tickets),
        len(batch.classified),
        len(batch.paused),
        len(batch.failed),
    )
    logger.info("Results in %s", settings.results_path)
    for ticket_id in batch.paused:
        logger.info(
            "Ticket %s waits for a human. Answer with: "
            "ticket-classifier resume %s --approve|--decline --note TEXT",
            ticket_id,
            ticket_id,
        )
    return batch


def resume(
    ticket_id: str, answer: HumanAnswer, settings: Settings
) -> ClassifiedTicket | None:
    """Answer a paused ticket, finish its run and add the result to the saved ones.

    Returns None if the run pauses again. Raises ``NotPausedError`` if the ticket has
    no paused run. Needs the database: the finished ticket is remembered.
    """
    with (
        open_workflow_context(settings, require_index=False) as context,
        open_checkpointer(settings.checkpoint_path) as checkpointer,
    ):
        workflow = build_workflow(checkpointer)
        # Checked before the span: a rejected resume is no resumed ticket.
        require_paused(workflow, ticket_id)
        with ticket_span(ticket_id, "resume", thread_id=thread_id(ticket_id)):
            result = resume_ticket(workflow, context, ticket_id, answer)
            if result is None:
                safe_log.info("Ticket %s is paused again", ticket_id)
                return None

            classified = to_classified_ticket(result)
            merge_results([classified], settings.results_path)
            safe_log.info("Ticket %s done", ticket_id)
            logger.info("Results in %s", settings.results_path)
            return classified
