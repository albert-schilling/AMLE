"""Customer memories in PostgreSQL: one line per finished ticket, scoped to its
customer. Same database and embedder as the knowledge base."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass

import numpy as np
import psycopg
from pgvector.psycopg import register_vector

from ..config import Settings
from ..knowledge import (
    EMBEDDING_DIMENSIONS,
    Embedder,
    KnowledgeDatabaseNotConfiguredError,
)
from ..models import Memory

# Primary key (customer_id, ticket_id): one memory per ticket, so a rerun or a
# resume cannot write a second one. embedding_model: vectors of different models
# are never compared. created_at: for a retention rule later.
SCHEMA = f"""
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS customer_memories (
    customer_id text NOT NULL,
    ticket_id text NOT NULL,
    text text NOT NULL,
    embedding_model text NOT NULL,
    embedding vector({EMBEDDING_DIMENSIONS}) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (customer_id, ticket_id)
);
"""


def create_memory_schema(connection: psycopg.Connection) -> None:
    """Create the extension and the table if missing. Safe to run every time."""
    connection.execute(SCHEMA)
    register_vector(connection)


@contextmanager
def open_memory_store(settings: Settings, embedder: Embedder) -> Generator[MemoryStore]:
    """The memory store in the knowledge database, on its own connection.

    Autocommit: a memory is saved the moment it is written, so a batch that fails
    later keeps it. Its ticket is finished by then and never writes it again.
    """
    url = settings.knowledge_database_url
    if url is None:
        raise KnowledgeDatabaseNotConfiguredError(
            "Set KNOWLEDGE_DATABASE_URL in .env, see .env.example"
        )
    with psycopg.connect(url.get_secret_value(), autocommit=True) as connection:
        create_memory_schema(connection)
        yield MemoryStore(connection, embedder)


@dataclass(frozen=True)
class MemoryStore:
    """Memories of all customers; every query is scoped to one of them."""

    connection: psycopg.Connection
    embedder: Embedder

    def write(self, customer_id: str, ticket_id: str, text: str) -> bool:
        """Remember ``text`` for the customer's ticket. False if it is there already.

        Embeds only a new memory: once, on write, never on recall.
        """
        exists = self.connection.execute(
            "SELECT 1 FROM customer_memories WHERE customer_id = %s AND ticket_id = %s",
            (customer_id, ticket_id),
        ).fetchone()
        if exists is not None:
            return False
        (vector,) = self.embedder.embed_passages([text])
        # DO NOTHING: a second process may have written it since the check.
        cursor = self.connection.execute(
            "INSERT INTO customer_memories"
            " (customer_id, ticket_id, text, embedding_model, embedding)"
            " VALUES (%s, %s, %s, %s, %s)"
            " ON CONFLICT (customer_id, ticket_id) DO NOTHING",
            (customer_id, ticket_id, text, self.embedder.model, vector),
        )
        return cursor.rowcount == 1

    def recall(
        self,
        customer_id: str,
        query: str,
        *,
        exclude_ticket_id: str,
        k: int,
        min_score: float,
    ) -> tuple[Memory, ...]:
        """The customer's ``k`` memories closest to ``query``, best first, none below
        ``min_score``. Never another customer's, never the excluded ticket's own.

        No memories is the normal case for a first ticket, not an error.
        """
        if k <= 0:
            raise ValueError("k must be positive")
        vector = self.embedder.embed_query(query)
        if not np.any(vector):  # no direction: cosine is undefined (NaN)
            return ()
        # customer_id = ... is the privacy boundary: keep it in every query.
        rows = self.connection.execute(
            "SELECT ticket_id, text, 1 - (embedding <=> %(query)s) AS score"
            " FROM customer_memories"
            " WHERE customer_id = %(customer_id)s"
            " AND ticket_id <> %(exclude)s"
            " AND embedding_model = %(model)s"
            " AND 1 - (embedding <=> %(query)s) >= %(min_score)s"
            " ORDER BY embedding <=> %(query)s LIMIT %(k)s",
            {
                "query": vector,
                "customer_id": customer_id,
                "exclude": exclude_ticket_id,
                "model": self.embedder.model,
                "min_score": min_score,
                "k": k,
            },
        ).fetchall()
        return tuple(
            Memory(ticket_id=ticket_id, text=text, score=score)
            for ticket_id, text, score in rows
        )
