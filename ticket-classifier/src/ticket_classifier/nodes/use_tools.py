from langgraph.runtime import Runtime

from ..config import get_settings
from ..llm import use_tools
from ..models import TicketState, TicketUpdate, ToolUse
from ..observability import get_loggers
from ..tools import guarded_tools
from .context import WorkflowContext, require_context
from .names import USE_TOOLS

logger, safe_log = get_loggers(__name__)


def node_use_tools(
    state: TicketState, runtime: Runtime[WorkflowContext]
) -> TicketUpdate:
    """Look up what the ticket needs with the tools of connected services, e.g. an
    order's status. A refund is only asked for here: it waits for a person. No
    tools connected: nothing to do, no model call."""

    context = require_context(runtime, USE_TOOLS)
    ticket = state["ticket"]
    # Refunds guarded for this ticket's customer; every call recorded.
    tools = guarded_tools(context.tools, state["customer"], runtime.stream_writer)

    if not tools.schemas():
        return {"tool_use": ToolUse()}

    settings = get_settings()

    runtime.stream_writer(
        {
            "event": "calling tools",
            "ticket_id": ticket.id,
            "model": settings.tool_model_name,
        }
    )

    tool_use = use_tools(ticket, tools)

    safe_log.info(
        "Ticket %s: %d tool calls, %d failed, %d blocked, %d refunds to approve: %s",
        ticket.id,
        len(tool_use.calls),
        tool_use.errors,
        tool_use.blocked,
        len(tool_use.refund_requests),
        ", ".join(call.name for call in tool_use.calls) or "none",
    )

    return {"tool_use": tool_use}
