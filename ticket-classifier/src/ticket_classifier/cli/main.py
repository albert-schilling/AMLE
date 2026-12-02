"""The command line: parse the arguments, set up logging, run one subcommand."""

from collections.abc import Callable
from functools import partial

import psycopg
from opentelemetry import trace
from pydantic import ValidationError

from ..config import Settings, get_settings
from ..database import DatabaseNotConfiguredError
from ..knowledge import (
    EmbeddingModelMissingError,
    KnowledgeIndexMissingError,
    NoDocumentsError,
    results_table,
    thresholds_table,
)
from ..observability import (
    TelemetrySetupError,
    configure_logging,
    configure_telemetry,
    get_loggers,
)
from ..storage import load_tickets
from ..tools import ToolServerUnavailableError
from ..workflow import NotPausedError
from . import kb, serve, tickets
from .args import (
    Args,
    KbEvalArgs,
    KbIndexArgs,
    McpServeArgs,
    ResumeArgs,
    RunArgs,
    parse_args,
)

logger, safe_log = get_loggers(__name__)
# A no-op tracer while telemetry is off; becomes real once a provider is set.
tracer = trace.get_tracer(__name__)

# The message names no data, so it may go to Loki.
SAFE_MESSAGE_ERRORS = (tickets.MissingApiKeyError, NotPausedError)
# Something the command needs is missing. The detail can name paths: full log only.
NOT_READY_ERRORS = (
    DatabaseNotConfiguredError,
    EmbeddingModelMissingError,
    KnowledgeIndexMissingError,
    NoDocumentsError,
)


def main(argv: list[str] | None = None) -> int:
    """Exit code: 0 ok, 1 some tickets failed, 2 bad input or setup."""
    args = parse_args(argv)  # first, so --help works without settings

    settings = get_settings()
    configure_logging(settings)
    if not isinstance(args, McpServeArgs):
        # The server makes no model call, and its stdout is the protocol.
        try:
            configure_telemetry(settings)  # before the first Anthropic client
        except TelemetrySetupError as error:
            logger.error(
                "%s. Check the OTEL_ settings or set OTEL_ENABLED=false", error
            )
            return 2

    name, command = choose_command(args, settings)
    # Root span of the command: every span and log line of this process is in it.
    with tracer.start_as_current_span(f"ticket-classifier {name}"):
        return exit_code(name, command)


def choose_command(args: Args, settings: Settings) -> tuple[str, Callable[[], int]]:
    """The subcommand's name and the function that runs it."""
    match args:
        case RunArgs():
            return "run", partial(handle_run, args, settings)
        case ResumeArgs():
            return "resume", partial(handle_resume, args, settings)
        case KbIndexArgs():
            return "kb-index", partial(handle_kb_index, settings)
        case KbEvalArgs():
            return "kb-eval", partial(handle_kb_eval, args, settings)
        case McpServeArgs():
            return "mcp-serve", partial(handle_mcp_serve, settings)


def exit_code(name: str, command: Callable[[], int]) -> int:
    """Run the command; a missing piece of setup is exit code 2, logged once."""
    try:
        return command()
    except SAFE_MESSAGE_ERRORS as error:
        safe_log.error("%s", error)
    except NOT_READY_ERRORS as error:
        safe_log.error("%s: not ready: %s", name, type(error).__name__)
        logger.error("%s", error)
    except psycopg.OperationalError as error:
        # Database down or login failed. The detail can name host and user.
        safe_log.error("Cannot reach the knowledge database: %s", type(error).__name__)
        logger.error("%s. Is it running? make db-up", error)
    except ToolServerUnavailableError as error:
        # The configured MCP server did not start. The detail can name paths.
        safe_log.error("Cannot start the MCP server: %s", type(error).__name__)
        logger.error("%s. Check MCP_SERVER_COMMAND and MCP_SERVER_ARGS", error)
    return 2


def handle_run(args: RunArgs, settings: Settings) -> int:
    """Load the tickets and run them all; 1 if some failed, 2 if the tickets
    cannot be loaded."""
    tickets_path = args.tickets or settings.tickets_path
    try:
        loaded = load_tickets(tickets_path)
    except (OSError, ValidationError) as error:
        # A validation error can quote the ticket text.
        safe_log.error("Cannot load tickets: %s", type(error).__name__)
        logger.error("Tickets file %s: %s", tickets_path, error)
        return 2
    safe_log.info("Loaded %d tickets", len(loaded))
    logger.info("Tickets file: %s", tickets_path)

    batch = tickets.run(loaded, settings)
    return 1 if batch.failed else 0


def handle_resume(args: ResumeArgs, settings: Settings) -> int:
    """Answer one paused ticket."""
    tickets.resume(args.ticket_id, args.answer, settings)
    return 0


def handle_kb_index(settings: Settings) -> int:
    """Index the knowledge base."""
    kb.index_knowledge(settings)
    return 0


def handle_kb_eval(args: KbEvalArgs, settings: Settings) -> int:
    """Compare chunk settings and thresholds, print the tables; 2 if the labelled
    questions cannot be loaded."""
    try:
        evaluation = kb.evaluate_knowledge(
            settings, args.chunk_settings, args.thresholds
        )
    except (OSError, ValidationError) as error:
        safe_log.error("Cannot compare chunk settings: %s", type(error).__name__)
        logger.error("%s", error)
        return 2
    print("Chunk settings\n")
    print(results_table(evaluation.chunk_settings))
    print(
        f"\nMinimum scores, chunk size {settings.chunk_size}, "
        f"overlap {settings.chunk_overlap}\n"
    )
    print(thresholds_table(evaluation.thresholds))
    return 0


def handle_mcp_serve(settings: Settings) -> int:
    """Serve until the client closes."""
    serve.serve_mcp(settings)
    return 0
