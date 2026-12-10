import pytest

from switchboard.domains.base import DomainError
from switchboard.domains.orders import OrderBook


def test_seeded_and_case_insensitive(tmp_path):
    book = OrderBook(tmp_path / "o.db")
    assert book.get("ord001").customer == "John Doe"
    assert [o.order_id for o in book.list("shipped")] == ["ORD002"]


def test_create_numbers_after_highest(tmp_path):
    book = OrderBook(tmp_path / "o.db")
    order = book.create("  Grace Hopper ")
    assert (order.order_id, order.customer, order.status) == ("ORD005", "Grace Hopper", "Pending")


def test_valid_transition_persists(tmp_path):
    path = tmp_path / "o.db"
    OrderBook(path).set_status("ORD002", "delivered")
    assert OrderBook(path).get("ORD002").status == "Delivered"


@pytest.mark.parametrize(
    ("order", "status", "message"),
    [
        ("ORD003", "Pending", "cannot move ORD003 from Delivered to Pending"),
        ("ORD001", "Teleported", "unknown status"),
        ("ORD999", "Shipped", "not found"),
    ],
)
def test_refusals(tmp_path, order, status, message):
    with pytest.raises(DomainError, match=message):
        OrderBook(tmp_path / "o.db").set_status(order, status)


def test_same_status_is_a_no_op(tmp_path):
    assert OrderBook(tmp_path / "o.db").set_status("ORD001", "Processing").status == "Processing"
