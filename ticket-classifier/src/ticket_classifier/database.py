"""The PostgreSQL database shared by the knowledge base and the customer memory.

Each store opens its own connection and creates its own tables.
"""

from collections.abc import Generator
from contextlib import contextmanager

import psycopg
from pydantic import SecretStr


class DatabaseNotConfiguredError(RuntimeError):
    """DATABASE_URL is not set."""


@contextmanager
def open_database(
    url: SecretStr | None, *, autocommit: bool = False
) -> Generator[psycopg.Connection]:
    """Connect, and close after use. Without autocommit, the ``with`` block is one
    transaction: committed on success, rolled back on an error."""
    if url is None:
        raise DatabaseNotConfiguredError("Set DATABASE_URL in .env, see .env.example")
    with psycopg.connect(url.get_secret_value(), autocommit=autocommit) as connection:
        yield connection
