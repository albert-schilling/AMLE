"""Shared test data; fixtures stay in conftest.py."""

from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta
from types import ModuleType
from typing import NotRequired, TypedDict

import numpy as np
from anthropic.types import Message, ToolParam
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime
from langgraph.types import StreamWriter
from mcp import ClientSession
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import JsonValue
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pytest_mock import MockerFixture

from ticket_classifier.config import get_settings
from ticket_classifier.knowledge import KnowledgeIndexMissingError
from ticket_classifier.llm import ToolProvider
from ticket_classifier.models import (
    Customer,
    EscalationRequest,
    HumanAnswer,
    KnowledgePassage,
    Memory,
    Reply,
    Retrieval,
    RetrievalResult,
    RetrievalStrategy,
    Ticket,
    TicketClassification,
    TicketState,
    ToolCall,
)
from ticket_classifier.nodes.context import (
    CustomerMemory,
    KnowledgeSearch,
    QueryWriter,
    StrategyChooser,
    WorkflowContext,
)
from ticket_classifier.tools import NoTools
from ticket_classifier.tools.session import Connect
from ticket_classifier.workflow.checkpoint import thread_config
from ticket_classifier.workflow.graph import build_workflow
from ticket_classifier.workflow.runner import resume_ticket, run_ticket

ALICE = Customer(
    id="1001",
    first_name="Alice",
    last_name="Smith",
    email="alice@example.com",
    account_age_days=430,
    past_refunds_90d=2,
    plan="pro",
    products=["Wendel", "Pip"],
)
"""The customer behind ``customer_id`` "1001" in the customers file of the tests."""

ORDERS = {
    "ORD-1": {"customer_id": "1001", "amount_paid": 50.0, "status": "delivered"},
    "ORD-2": {"customer_id": "1001", "amount_paid": 900.0, "status": "delivered"},
    "ORD-9": {"customer_id": "2002", "amount_paid": 50.0, "status": "delivered"},
}
"""The orders of the test order server: two of ALICE, one of another customer."""

HIGH = TicketClassification(category="billing", priority="high", asks_for_refund=False)
LOW = TicketClassification(category="billing", priority="low", asks_for_refund=False)


class KeywordEmbedder:
    """Fake embedder: one dimension per known word, counted. No model, no download.

    Texts with shared keywords point the same way; others are orthogonal.
    """

    model = "fake-keyword"
    dimensions = 384

    def __init__(
        self,
        keywords: tuple[str, ...] = ("refund", "shipping", "warranty", "password"),
    ) -> None:
        self.keywords = keywords
        self.embedded_texts = 0

    def vector(self, text: str) -> np.ndarray:
        words = text.lower().split()
        vector = np.zeros(self.dimensions, dtype=np.float32)
        for position, keyword in enumerate(self.keywords):
            vector[position] = sum(word.startswith(keyword) for word in words)
        return vector

    def embed_passages(self, texts: Sequence[str]) -> list[np.ndarray]:
        self.embedded_texts += len(texts)
        return [self.vector(text) for text in texts]

    def embed_query(self, text: str) -> np.ndarray:
        return self.vector(text)


TODAY = date(2026, 12, 1)

REFUND_PASSAGE = KnowledgePassage(
    source="refunds.md", ordinal=1, text="Refunds take 5 business days.", score=0.9
)


WEAK_PASSAGE = KnowledgePassage(
    source="shipping.md", ordinal=2, text="Parcels ship in 2 days.", score=0.3
)


def retrieval_result(
    *passages: KnowledgePassage, weak: Sequence[KnowledgePassage] = ()
) -> RetrievalResult:
    """A retrieval result as ``retrieve_knowledge`` stores it, with the configured
    minimum score."""
    return RetrievalResult(
        passages=passages,
        weak=tuple(weak),
        min_score=get_settings().knowledge_min_score,
    )


def retrieved(
    *passages: KnowledgePassage,
    weak: Sequence[KnowledgePassage] = (),
    queries: Sequence[str] = ("query",),
) -> Retrieval:
    """A retrieval after ``retrieve_knowledge``, not judged yet."""
    return Retrieval(
        queries=tuple(queries), result=retrieval_result(*passages, weak=weak)
    )


def echo_query(ticket: Ticket, retrieval: Retrieval) -> str:
    """Fake ``write_query``: the ticket text is the query."""
    return ticket.text


def always(strategy: RetrievalStrategy) -> StrategyChooser:
    """Fake ``choose_strategy``: the same strategy for every ticket."""

    def choose(ticket: Ticket) -> RetrievalStrategy:
        return strategy

    return choose


def make_context(
    knowledge: KnowledgeSearch,
    write_query: QueryWriter = echo_query,
    choose_strategy: StrategyChooser | None = None,
    memory: CustomerMemory | None = None,
    tools: ToolProvider | None = None,
) -> WorkflowContext:
    """The context a run gets; by default it searches iteratively, has an empty
    memory and no tools."""
    return WorkflowContext(
        knowledge=knowledge,
        memory=memory or FakeMemory(),
        tools=tools or NoTools(),
        write_query=write_query,
        choose_strategy=choose_strategy or always("iterative"),
    )


def runtime(
    knowledge: KnowledgeSearch,
    write_query: QueryWriter = echo_query,
    memory: CustomerMemory | None = None,
    tools: ToolProvider | None = None,
    stream_writer: StreamWriter | None = None,
) -> Runtime[WorkflowContext]:
    """The runtime a node gets inside a run, for calling it alone. Events go to
    ``stream_writer`` if given."""
    context = make_context(knowledge, write_query, memory=memory, tools=tools)
    if stream_writer is None:
        return Runtime(context=context)

    return Runtime(context=context, stream_writer=stream_writer)


class GraphRun:
    """Runs tickets on one graph and one context, as runs of the CLI would: a paused
    ticket can be resumed."""

    def __init__(self, context: WorkflowContext) -> None:
        self.workflow = build_workflow(InMemorySaver())
        self.context = context

    def __call__(self, ticket: Ticket) -> TicketState | None:
        return run_ticket(self.workflow, self.context, ticket)

    def resume(self, ticket_id: str, answer: HumanAnswer) -> TicketState | None:
        return resume_ticket(self.workflow, self.context, ticket_id, answer)

    def review_request(self, ticket_id: str) -> EscalationRequest:
        """What the paused ticket shows the reviewer."""
        (pending,) = self.workflow.get_state(thread_config(ticket_id)).interrupts
        request: EscalationRequest = pending.value

        return request


class ScriptedQueries:
    """Fake ``write_query``: one answer per call, in order. An exception in the list
    is raised instead of returned. Records the retrieval each call got."""

    def __init__(self, *answers: str | Exception) -> None:
        self.answers = list(answers)
        self.calls: list[Retrieval] = []

    def __call__(self, ticket: Ticket, retrieval: Retrieval) -> str:
        self.calls.append(retrieval)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeKnowledge:
    """Fake knowledge base: the passages in ``by_query`` for a query listed there,
    else ``passages``; records the queries."""

    def __init__(self, passages: Sequence[KnowledgePassage] = (REFUND_PASSAGE,)):
        self.passages = list(passages)
        self.by_query: dict[str, list[KnowledgePassage]] = {}
        self.queries: list[tuple[str, int]] = []  # (query, k)
        self.index_missing = False

    def require_index(self) -> int:
        if self.index_missing:
            raise KnowledgeIndexMissingError("No knowledge index. Run: make kb-index")
        return 1

    def search(self, query: str, k: int) -> list[KnowledgePassage]:
        self.queries.append((query, k))
        return self.by_query.get(query, self.passages)[:k]


class FakeMemory:
    """Fake memory store: keeps the writes in a dict. Recall returns all of the
    customer's other memories, in write order, with score 1.0: no similarity. The
    real ranking is tested against PostgreSQL."""

    def __init__(self) -> None:
        self.texts: dict[tuple[str, str], str] = {}  # (customer_id, ticket_id)
        self.recalls: list[tuple[str, str]] = []  # (customer_id, query)

    def write(self, customer_id: str, ticket_id: str, text: str) -> bool:
        if self.texts.get((customer_id, ticket_id)) == text:
            return False
        self.texts[customer_id, ticket_id] = text
        return True

    def recall(
        self,
        customer_id: str,
        query: str,
        *,
        exclude_ticket_id: str,
        k: int,
        min_score: float,
    ) -> tuple[Memory, ...]:
        self.recalls.append((customer_id, query))
        return tuple(
            Memory(ticket_id=ticket_id, text=text, score=1.0)
            for (owner, ticket_id), text in self.texts.items()
            if owner == customer_id and ticket_id != exclude_ticket_id
        )[:k]


class FakeTools:
    """Fake tool provider: one answer per tool name, a result dict or an error
    string; records the calls. A name it does not know is an error, as on a server.
    ``schemas`` replaces the plain schemas it offers for its answers."""

    def __init__(
        self,
        *,
        schemas: list[ToolParam] | None = None,
        **answers: dict[str, JsonValue] | str,
    ) -> None:
        self.answers = answers
        self.calls: list[tuple[str, dict[str, JsonValue]]] = []
        self.given_schemas = schemas

    def schemas(self) -> list[ToolParam]:
        if self.given_schemas is not None:
            return self.given_schemas

        return [
            {
                "name": name,
                "description": f"{name} tool",
                "input_schema": {"type": "object"},
            }
            for name in self.answers
        ]

    def call(self, name: str, arguments: dict[str, JsonValue]) -> ToolCall:
        self.calls.append((name, arguments))
        answer = self.answers.get(name, f"Unknown tool: {name}")
        if isinstance(answer, str):
            return ToolCall(name=name, arguments=arguments, error=answer)
        return ToolCall(name=name, arguments=arguments, result=answer)


def tool_turn(
    *calls: tuple[str, dict[str, JsonValue]], stop_reason: str = "tool_use"
) -> Message:
    """A model answer asking for tools: (name, input) per call, ids toolu_0, ..."""
    return Message.model_validate(
        {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": "test",
            "content": [
                {"type": "tool_use", "id": f"toolu_{n}", "name": name, "input": args}
                for n, (name, args) in enumerate(calls)
            ],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }
    )


def done() -> Message:
    return Message.model_validate(
        {
            "id": "msg_done",
            "type": "message",
            "role": "assistant",
            "model": "test",
            "content": [{"type": "text", "text": "done"}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }
    )


REPLY_TEXT = "Thanks for reaching out, the team is looking into it."
REPLY = Reply(text=REPLY_TEXT, citations=[])  # what reply_message() turns into


class ReplyBlock(TypedDict):
    """A text block of a fake reply; ``cited`` holds (search result index, quote)."""

    text: str
    cited: NotRequired[list[tuple[int, str]]]


def reply_message(*blocks: ReplyBlock, stop_reason: str = "end_turn") -> Message:
    """An API answer as ``messages.create`` returns it. A block is ``{"text": ...}``,
    optionally with ``"cited": [(search_result_index, cited_text), ...]``."""
    content = [
        {
            "type": "text",
            "text": block["text"],
            "citations": [
                {
                    "type": "search_result_location",
                    "search_result_index": index,
                    "cited_text": cited_text,
                    "source": "ignored",  # build_reply maps by index, not by source
                    "title": None,
                    "start_block_index": 0,
                    "end_block_index": 1,
                }
                for index, cited_text in block.get("cited", [])
            ]
            or None,
        }
        for block in (blocks or ({"text": REPLY_TEXT},))
    ]
    return Message.model_validate(
        {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": "test",
            "content": content,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }
    )


def in_memory_connect(server: FastMCP, timeout: timedelta) -> Connect:
    """A connection to a server in this process, like ``stdio_connect`` for a
    subprocess."""

    def connect() -> AbstractAsyncContextManager[ClientSession]:
        return create_connected_server_and_client_session(
            server, read_timeout_seconds=timeout
        )

    return connect


TriageOutcome = TicketClassification | str | None | Exception


class TriageFake:
    """The triage model, faked: the first line of the ticket picks the outcome in
    ``outcomes``, default ``LOW``. An outcome is a classification, a raw text the
    model sends (invalid: retried, then ``TriageError``), None (no valid output) or
    an exception to raise. Counts the model calls, keeps the last prompt."""

    def __init__(self) -> None:
        self.outcomes: dict[str, TriageOutcome] = {}
        self.call_count = 0
        self.last_prompt = ""

    def model(self, name: str) -> FunctionModel:
        return FunctionModel(self.respond)

    def respond(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.call_count += 1
        self.last_prompt = user_prompt(messages)
        text = self.last_prompt.split("<ticket>\n")[1].split("\n")[0]

        outcome = self.outcomes.get(text, LOW)
        if isinstance(outcome, Exception):
            raise outcome
        if outcome is None:
            outcome = "no classification"
        if isinstance(outcome, TicketClassification):
            outcome = outcome.model_dump_json()

        return ModelResponse(parts=[TextPart(outcome)])


class ScriptedModel:
    """A fake model that gives ``answers`` in turn, one per call. Keeps what each
    call got: the model name, the prompt and the ``AgentInfo`` (instructions,
    settings)."""

    def __init__(self, *answers: str) -> None:
        self.answers = answers
        self.names: list[str] = []
        self.prompts: list[str] = []
        self.calls: list[AgentInfo] = []

    def model(self, name: str) -> FunctionModel:
        self.names.append(name)
        return FunctionModel(self.respond)

    def respond(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.calls.append(info)
        self.prompts.append(user_prompt(messages))

        return ModelResponse(parts=[TextPart(self.answers[len(self.calls) - 1])])


def scripted(mocker: MockerFixture, module: ModuleType, *answers: str) -> ScriptedModel:
    """Run the model call in ``module`` on a model that gives these answers."""

    script = ScriptedModel(*answers)
    mocker.patch.object(module, "anthropic_model", script.model)

    return script


def user_prompt(messages: list[ModelMessage]) -> str:
    """The first user prompt of a run: the triage prompt."""
    for message in messages:
        if not isinstance(message, ModelRequest):
            continue
        for part in message.parts:
            if isinstance(part, UserPromptPart) and isinstance(part.content, str):
                return part.content

    raise AssertionError("no user prompt")
