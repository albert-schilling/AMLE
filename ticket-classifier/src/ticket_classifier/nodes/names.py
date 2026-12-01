"""The graph's names: node names, as they appear in the graph, the trace and
``StateSnapshot.next``, and the edge labels of routers that return labels."""

from typing import Final

# Final: type checkers see each name as its Literal, e.g. for route_after_draft.
GET_CUSTOMER: Final = "get_customer"
RECALL_MEMORY: Final = "recall_memory"
USE_TOOLS: Final = "use_tools"
CHOOSE_STRATEGY: Final = "choose_strategy"
FORMULATE_QUERY: Final = "formulate_query"
RETRIEVE_KNOWLEDGE: Final = "retrieve_knowledge"
CRITIQUE_RETRIEVAL: Final = "critique_retrieval"
TRIAGE: Final = "triage"
DRAFT_REPLY: Final = "draft_reply"
WRITE_PENDING_MEMORY: Final = "write_pending_memory"
HUMAN_REVIEW: Final = "human_review"
ISSUE_REFUNDS: Final = "issue_refunds"
MARK_HANDLED: Final = "mark_handled"
WRITE_MEMORY: Final = "write_memory"

# Edge labels of route_by_strategy: the strategies; graph.py maps them to nodes.
DIRECT: Final = "direct"
RETRIEVE: Final = "retrieve"
ITERATIVE: Final = "iterative"

# Edge labels of route_after_critique; graph.py maps them to nodes.
REFORMULATE: Final = "reformulate"
RETRIEVAL_DONE: Final = "retrieval_done"
