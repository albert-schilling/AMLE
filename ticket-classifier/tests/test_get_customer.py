import logging

import pytest

from ticket_classifier.nodes import node_get_customer


def test_customer_found(customers_file, make_ticket):
    update = node_get_customer({"ticket": make_ticket(customer_id="1001")})

    assert update["customer"].first_name == "Alice"


def test_ticket_without_customer_id(customers_file, make_ticket):
    update = node_get_customer({"ticket": make_ticket(customer_id=None)})

    assert update == {"customer": None}


def test_unknown_customer_is_logged(customers_file, make_ticket, caplog):
    update = node_get_customer({"ticket": make_ticket(customer_id="9999")})

    assert update == {"customer": None}
    assert ("Customer 9999 not found", logging.WARNING) in [
        (r.getMessage(), r.levelno) for r in caplog.records
    ]


@pytest.mark.parametrize("problem", ["malformed record", "unreadable file"])
def test_unreadable_customer_data_is_logged(
    customers_file, make_ticket, caplog, problem
):
    if problem == "malformed record":
        customers_file.write_text('{"1001": {"id": "1001"}}')
    else:
        customers_file.unlink()

    update = node_get_customer({"ticket": make_ticket(customer_id="1001")})

    assert update == {"customer": None}
    assert ("Cannot read customer 1001", logging.ERROR) in [
        (r.getMessage(), r.levelno) for r in caplog.records
    ]
