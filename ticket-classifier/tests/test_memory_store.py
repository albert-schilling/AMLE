"""The memory store against PostgreSQL (``make test-db``), with a keyword embedder."""

import os
import uuid

import psycopg
import pytest
from helpers import KeywordEmbedder
from pydantic import SecretStr

from ticket_classifier.config import Settings
from ticket_classifier.database import DatabaseNotConfiguredError
from ticket_classifier.knowledge import EMBEDDING_DIMENSIONS
from ticket_classifier.memory.store import (
    MemoryStore,
    create_memory_schema,
    open_memory_store,
)

postgres = pytest.mark.postgres


@pytest.fixture
def embedder():
    return KeywordEmbedder()


@pytest.fixture
def store(knowledge_db, embedder):
    """A store on the rolled-back test connection: nothing stays."""
    create_memory_schema(knowledge_db)
    knowledge_db.execute("DELETE FROM customer_memories")  # earlier runs' rows
    return MemoryStore(knowledge_db, embedder)


def recall(store, customer_id, query, exclude="T-now", k=3, min_score=0.5):
    return store.recall(
        customer_id, query, exclude_ticket_id=exclude, k=k, min_score=min_score
    )


def test_missing_database_url_names_the_fix(embedder):
    settings = Settings(database_url=None)

    with pytest.raises(DatabaseNotConfiguredError, match="DATABASE_URL"):
        with open_memory_store(settings, embedder):
            pass


@postgres
def test_schema_can_be_created_twice(knowledge_db):
    create_memory_schema(knowledge_db)
    create_memory_schema(knowledge_db)

    tables = knowledge_db.execute(
        "SELECT tablename FROM pg_tables WHERE tablename = 'customer_memories'"
    ).fetchall()
    assert tables == [("customer_memories",)]


@postgres
def test_same_text_is_written_and_embedded_once(store, embedder):
    assert store.write("A", "T-1", "refund late") is True
    assert store.write("A", "T-1", "refund late") is False

    assert embedder.embedded_texts == 1


@postgres
def test_new_text_replaces_the_line_and_its_embedding(store):
    store.write("A", "T-1", "refund late")
    assert store.write("A", "T-1", "shipping late") is True

    rows = store.connection.execute(
        "SELECT text FROM customer_memories WHERE customer_id = 'A'"
    ).fetchall()
    assert rows == [("shipping late",)]
    assert recall(store, "A", "refund") == ()
    assert [m.text for m in recall(store, "A", "shipping")] == ["shipping late"]


@postgres
def test_recall_is_best_first_and_drops_the_weak(store):
    store.write("A", "T-1", "refund late")
    store.write("A", "T-2", "shipping slow")  # orthogonal to the query: score 0
    store.write("A", "T-3", "refund for shipping")  # cosine 0.71

    memories = recall(store, "A", "where is my refund")

    assert [m.ticket_id for m in memories] == ["T-1", "T-3"]
    assert memories[0].score == pytest.approx(1.0)
    assert memories[1].score == pytest.approx(0.707, abs=0.01)


@postgres
def test_recall_keeps_k_and_leaves_out_the_current_ticket(store):
    for number in range(1, 5):
        store.write("A", f"T-{number}", "refund")

    memories = recall(store, "A", "refund", exclude="T-1", k=2)

    assert len(memories) == 2
    assert "T-1" not in {m.ticket_id for m in memories}


@postgres
def test_unknown_customer_recalls_nothing(store):
    store.write("A", "T-1", "refund late")

    assert recall(store, "nobody", "refund late") == ()


@postgres
def test_another_customer_never_recalls_a_memory_worded_like_its_ticket(store):
    store.write("A", "T-1", "refund late for my warranty claim")

    assert recall(store, "B", "refund late for my warranty claim") == ()
    assert recall(store, "A", "refund late for my warranty claim") != ()


@postgres
def test_memories_of_another_embedding_model_are_not_compared(store):
    store.connection.execute(
        "INSERT INTO customer_memories"
        " (customer_id, ticket_id, text, embedding_model, embedding)"
        " VALUES ('A', 'T-1', 'refund', 'other-model', %s)",
        ([1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 1),),
    )

    assert recall(store, "A", "refund") == ()


@postgres
def test_query_without_known_words_recalls_nothing(store):
    store.write("A", "T-1", "refund late")

    assert recall(store, "A", "hello there") == ()  # zero vector: no direction


@postgres
def test_written_memory_is_saved_at_once_and_seen_by_a_new_connection(embedder):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("needs TEST_DATABASE_URL, run make test-db")
    settings = Settings(database_url=SecretStr(url))
    customer = f"test-{uuid.uuid4()}"  # committed for real, so unique and removed
    try:
        with open_memory_store(settings, embedder) as store:
            store.write(customer, "T-1", "refund late")
            # Still open: autocommit has saved it already.
            with psycopg.connect(url) as other:
                count = other.execute(
                    "SELECT count(*) FROM customer_memories WHERE customer_id = %s",
                    (customer,),
                ).fetchone()
            assert count == (1,)

        with open_memory_store(settings, embedder) as reopened:
            assert [m.ticket_id for m in recall(reopened, customer, "refund")] == [
                "T-1"
            ]
    finally:
        with psycopg.connect(url) as cleanup:
            cleanup.execute(
                "DELETE FROM customer_memories WHERE customer_id = %s", (customer,)
            )
