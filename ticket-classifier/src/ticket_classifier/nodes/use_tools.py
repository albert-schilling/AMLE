from langgraph.runtime import Runtime

from ..config import get_settings
from ..llm import use_tools
from ..models import ToolUse, TriageState, TriageUpdate
from ..observability import get_loggers
from ..workflow.context import WorkflowContext, require_context
from .names import USE_TOOLS

logger, safe_log = get_loggers(__name__)


def node_use_tools(
    state: TriageState, runtime: Runtime[WorkflowContext]
) -> TriageUpdate:
    """Look up what the ticket needs with the tools of connected services, e.g. an
    order's status. No tools connected: nothing to do, no model call."""

    context = require_context(runtime, USE_TOOLS)

    if not context.tools.schemas():
        return {"tool_use": ToolUse()}

    ticket = state["ticket"]

    settings = get_settings()

    runtime.stream_writer(
        {
            "event": "calling tools",
            "ticket_id": ticket.id,
            "model": settings.tool_model or settings.model,
        }
    )

    tool_use = use_tools(ticket, context.tools)

    safe_log.info(
        "Ticket %s: %d tool calls, %d failed: %s",
        ticket.id,
        len(tool_use.calls),
        tool_use.errors,
        ", ".join(call.name for call in tool_use.calls) or "none",
    )

    return {"tool_use": tool_use}
