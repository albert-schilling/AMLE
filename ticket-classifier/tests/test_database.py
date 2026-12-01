"""The shared database connection."""

import pytest

from ticket_classifier.database import DatabaseNotConfiguredError, open_database


def test_missing_database_url_names_the_fix():
    with pytest.raises(DatabaseNotConfiguredError, match="DATABASE_URL"):
        with open_database(None):
            pass
