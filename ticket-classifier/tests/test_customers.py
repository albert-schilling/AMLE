import json

import pytest
from pydantic import ValidationError

from ticket_classifier.storage.customers import get_customer


def test_known_id_returns_the_customer(customers_file):
    customer = get_customer("1001")

    assert customer is not None
    assert customer.first_name == "Alice"


def test_unknown_id_returns_none(customers_file):
    assert get_customer("9999") is None


def test_malformed_record_raises(customers_file):
    customers_file.write_text(json.dumps({"1001": {"id": "1001"}}))

    with pytest.raises(ValidationError):
        get_customer("1001")


def test_customers_file_is_read_once(customers_file):
    get_customer("1001")
    customers_file.write_text("{}")

    customer = get_customer("1001")

    assert customer is not None  # served from cache
