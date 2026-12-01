from pathlib import Path

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from ..models import TicketState
from ..nodes import (
    WorkflowContext,
    node_choose_strategy,
    node_critique_retrieval,
    node_draft_reply,
    node_formulate_query,
    node_get_customer,
    node_human_review,
    node_issue_refunds,
    node_mark_handled,
    node_recall_memory,
    node_retrieve_knowledge,
    node_triage,
    node_use_tools,
    node_write_memory,
    node_write_pending_memory,
    route_after_critique,
    route_after_draft,
    route_after_review,
    route_by_strategy,
)
from ..nodes.names import (
    CHOOSE_STRATEGY,
    CRITIQUE_RETRIEVAL,
    DIRECT,
    DRAFT_REPLY,
    FORMULATE_QUERY,
    GET_CUSTOMER,
    HUMAN_REVIEW,
    ISSUE_REFUNDS,
    ITERATIVE,
    MARK_HANDLED,
    RECALL_MEMORY,
    REFORMULATE,
    RETRIEVAL_DONE,
    RETRIEVE,
    RETRIEVE_KNOWLEDGE,
    TRIAGE,
    USE_TOOLS,
    WRITE_MEMORY,
    WRITE_PENDING_MEMORY,
)

# State, runtime context, input and output types of the compiled graph.
Workflow = CompiledStateGraph[TicketState, WorkflowContext, TicketState, TicketState]


def build_workflow(
    checkpointer: BaseCheckpointSaver[str] | None = None,
) -> Workflow:
    """Wire the nodes and compile. A checkpointer makes the runs resumable.

    Every run needs a ``WorkflowContext``: memory, tools, knowledge base, model
    calls.
    """
    builder = StateGraph(TicketState, context_schema=WorkflowContext)

    builder.add_node(GET_CUSTOMER, node_get_customer)
    builder.add_node(RECALL_MEMORY, node_recall_memory)
    builder.add_node(USE_TOOLS, node_use_tools)
    builder.add_node(CHOOSE_STRATEGY, node_choose_strategy)
    builder.add_node(FORMULATE_QUERY, node_formulate_query)
    builder.add_node(RETRIEVE_KNOWLEDGE, node_retrieve_knowledge)
    builder.add_node(CRITIQUE_RETRIEVAL, node_critique_retrieval)
    builder.add_node(TRIAGE, node_triage)
    builder.add_node(DRAFT_REPLY, node_draft_reply)
    builder.add_node(WRITE_PENDING_MEMORY, node_write_pending_memory)
    builder.add_node(HUMAN_REVIEW, node_human_review)
    builder.add_node(ISSUE_REFUNDS, node_issue_refunds)
    builder.add_node(MARK_HANDLED, node_mark_handled)
    builder.add_node(WRITE_MEMORY, node_write_memory)

    builder.add_edge(START, GET_CUSTOMER)
    # Memory brackets the run: recalled before anything is drafted, written last.
    # A paused ticket is written before the pause too, so follow-ups see it.
    builder.add_edge(GET_CUSTOMER, RECALL_MEMORY)
    # Tool results reach triage and the reply, whatever the strategy.
    builder.add_edge(RECALL_MEMORY, USE_TOOLS)
    builder.add_edge(USE_TOOLS, CHOOSE_STRATEGY)
    # How hard to search: direct skips the search, both others start it.
    builder.add_conditional_edges(
        CHOOSE_STRATEGY,
        route_by_strategy,
        {DIRECT: TRIAGE, RETRIEVE: FORMULATE_QUERY, ITERATIVE: FORMULATE_QUERY},
    )
    builder.add_edge(FORMULATE_QUERY, RETRIEVE_KNOWLEDGE)
    builder.add_edge(RETRIEVE_KNOWLEDGE, CRITIQUE_RETRIEVAL)
    # The only cycle: a weak search goes back for a reworded query.
    builder.add_conditional_edges(
        CRITIQUE_RETRIEVAL,
        route_after_critique,
        {REFORMULATE: FORMULATE_QUERY, RETRIEVAL_DONE: TRIAGE},
    )
    builder.add_edge(TRIAGE, DRAFT_REPLY)
    builder.add_conditional_edges(DRAFT_REPLY, route_after_draft)
    builder.add_edge(WRITE_PENDING_MEMORY, HUMAN_REVIEW)
    # Money moves only after a person approved: refunds are issued after review.
    builder.add_conditional_edges(HUMAN_REVIEW, route_after_review)
    builder.add_edge(ISSUE_REFUNDS, WRITE_MEMORY)
    # A ticket is done once it is handled or a human answered: then remember it.
    builder.add_edge(MARK_HANDLED, WRITE_MEMORY)
    builder.add_edge(WRITE_MEMORY, END)

    return builder.compile(checkpointer=checkpointer)


def write_mermaid(workflow: Workflow, path: Path) -> None:
    """Save the graph as a mermaid diagram."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(workflow.get_graph().draw_mermaid(), encoding="utf-8")
