from functools import cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    anthropic_api_key: SecretStr | None = None  # needed only for model calls
    model: str = "claude-haiku-4-5"
    max_tokens: int = 4_000
    reply_model: str | None = None  # model for draft_reply; None: the same as MODEL
    reply_max_tokens: int = Field(default=1_000, gt=0)
    query_model: str | None = None  # model for search queries; None: MODEL
    query_max_tokens: int = Field(default=200, gt=0)  # a few keywords
    strategy_model: str | None = None  # model for choose_strategy; None: MODEL
    strategy_max_tokens: int = Field(default=50, gt=0)  # one label as JSON
    # Tools from an MCP server, e.g. order status. No command: no tools, no tool call.
    mcp_server_command: str | None = None  # e.g. python
    # JSON list in .env, e.g. ["services/order_status_server.py"]
    mcp_server_args: list[str] = []
    tool_model: str | None = None  # model that decides on tool calls; None: MODEL
    tool_max_tokens: int = Field(default=500, gt=0)  # tool calls, no prose
    tool_max_calls: int = Field(default=3, ge=1)  # tool calls per ticket, all rounds
    tool_timeout_seconds: float = Field(default=10, gt=0)  # per tool call
    # Offer issue_refund (order server). Every refund still waits for a person.
    refunds_enabled: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_file: Path | None = None  # also write the logs to this file, if set
    event_log_file: Path = Path("output/events.jsonl")  # one JSON line per event
    tickets_path: Path = Path("fixtures/tickets.json")
    customers_path: Path = Path("fixtures/customers.json")
    results_path: Path = Path("output/results.json")
    graph_path: Path = Path("output/graph.mmd")  # mermaid diagram of the workflow
    checkpoint_path: Path = Path("output/checkpoints.db")  # saved workflow runs

    # OpenTelemetry (traces, metrics, logs). The names are the standard OTEL_* env
    # vars; the SDK reads only os.environ, so these values are handed to it at start.
    otel_enabled: bool = False  # off: no instrumentation, nothing is sent
    otel_service_name: str = "ticket-classifier"
    # OTLP HTTP endpoint of the collector; "" prints telemetry to the console.
    otel_exporter_otlp_endpoint: str = "http://localhost:4318"
    # Extra resource attributes, "key=value,key=value". service.version comes from
    # the package version.
    otel_resource_attributes: str = (
        "service.namespace=amle,deployment.environment.name=local"
    )

    # PostgreSQL for the knowledge base and the customer memory.
    # postgresql://user:password@localhost:5432/knowledge, see database/.env.
    database_url: SecretStr | None = None

    # Knowledge base: policy documents, embedded locally, stored in PostgreSQL.
    knowledge_base_path: Path = Path("data/knowledge_base")  # one .md file per policy

    embedding_model: str = "BAAI/bge-small-en-v1.5"
    # Not fastembed's default (the temp dir), so the model is downloaded only once.
    embedding_cache_path: Path = Path("output/fastembed")
    # One chunk per paragraph; a paragraph over CHUNK_SIZE words is cut into windows
    # sharing CHUNK_OVERLAP words. The longest policy paragraph has 55 words.
    chunk_size: int = Field(default=60, gt=0)  # most words per chunk
    chunk_overlap: int = Field(default=20, ge=0)
    knowledge_top_k: int = Field(default=3, gt=0)  # passages per ticket
    # Passages below this cosine similarity are left out of prompt and reply. 0.65
    # from make kb-eval: keeps the answers found, leaves 7 of 8 unanswerable
    # questions without a passage.
    knowledge_min_score: float = Field(default=0.65, ge=-1, le=1)
    # Searches per ticket: the first query, then rewords while no passage passes
    # knowledge_min_score. Bounds the retrieval loop.
    knowledge_max_attempts: int = Field(default=3, ge=1)
    # Labelled questions for make kb-eval; outside the knowledge base, never indexed.
    knowledge_questions_path: Path = Path("data/eval/knowledge_questions.json")

    # Customer memory: one line per finished ticket, in the knowledge database.
    memory_top_k: int = Field(default=3, gt=0)  # earlier tickets per ticket
    # Below KNOWLEDGE_MIN_SCORE on purpose: a weak passage would ground a factual
    # reply, a weak memory only adds background that a person reviews. Above 0.5,
    # where unrelated texts score with this embedding model.
    memory_min_score: float = Field(default=0.6, ge=-1, le=1)
    # Ticket text per memory line; every later reply prompt carries the line.
    memory_text_max_chars: int = Field(default=500, gt=0)

    @model_validator(mode="after")
    def overlap_smaller_than_chunk(self) -> Self:
        """Each chunk must start after the previous one, or chunking never ends."""
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("chunk_overlap must be smaller than chunk_size")
        return self

    # The model each call uses: its own setting, else MODEL. Decided only here.
    @property
    def reply_model_name(self) -> str:
        return self.reply_model or self.model

    @property
    def query_model_name(self) -> str:
        return self.query_model or self.model

    @property
    def strategy_model_name(self) -> str:
        return self.strategy_model or self.model

    @property
    def tool_model_name(self) -> str:
        return self.tool_model or self.model


@cache
def get_settings() -> Settings:
    """Load settings once; the environment and .env are read on first use."""
    return Settings()
