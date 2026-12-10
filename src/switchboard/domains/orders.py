"""Orders: a SQLite-backed order desk."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from switchboard.domains.base import DomainError, data_dir

STATUSES = ("Pending", "Processing", "Shipped", "Delivered", "Cancelled", "Returned")

# Allowed moves. Terminal states (Cancelled, Returned) go nowhere.
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "Pending": ("Processing", "Cancelled"),
    "Processing": ("Shipped", "Cancelled"),
    "Shipped": ("Delivered", "Returned"),
    "Delivered": ("Returned",),
    "Cancelled": (),
    "Returned": (),
}

SEED = [
    ("ORD001", "John Doe", "Processing", "2026-03-25T10:00:00+00:00"),
    ("ORD002", "Jane Smith", "Shipped", "2026-03-24T15:30:00+00:00"),
    ("ORD003", "Bob Johnson", "Delivered", "2026-03-23T12:00:00+00:00"),
    ("ORD004", "Alice Brown", "Pending", "2026-03-25T11:45:00+00:00"),
]


@dataclass(frozen=True)
class Order:
    order_id: str
    customer: str
    status: str
    created_at: str
    updated_at: str

    def as_dict(self) -> dict[str, str]:
        return self.__dict__.copy()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class OrderBook:
    """Orders stored in one SQLite file. Seeded with demo orders on first use."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else data_dir() / "orders.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS orders ("
                " order_id TEXT PRIMARY KEY, customer TEXT NOT NULL, status TEXT NOT NULL,"
                " created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )
            if db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0:
                db.executemany(
                    "INSERT INTO orders VALUES (?, ?, ?, ?, ?)",
                    [(o, c, s, t, t) for o, c, s, t in SEED],
                )

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def get(self, order_id: str) -> Order:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT * FROM orders WHERE order_id = ?", (order_id.strip().upper(),)
            ).fetchone()
        if row is None:
            raise DomainError(f"order {order_id!r} not found")
        return Order(*row)

    def list(self, status: str | None = None) -> list[Order]:
        query, args = "SELECT * FROM orders", ()
        if status:
            query, args = query + " WHERE status = ?", (_canonical_status(status),)
        with closing(self._connect()) as db:
            rows = db.execute(query + " ORDER BY order_id", args).fetchall()
        return [Order(*r) for r in rows]

    def create(self, customer: str) -> Order:
        if not customer.strip():
            raise DomainError("customer is required")
        with closing(self._connect()) as db, db:
            ids = [r[0] for r in db.execute("SELECT order_id FROM orders")]
            numbers = [int(i[3:]) for i in ids if i.startswith("ORD") and i[3:].isdigit()]
            order_id = f"ORD{max(numbers, default=0) + 1:03d}"
            now = _now()
            db.execute(
                "INSERT INTO orders VALUES (?, ?, 'Pending', ?, ?)",
                (order_id, customer.strip(), now, now),
            )
        return self.get(order_id)

    def set_status(self, order_id: str, status: str) -> Order:
        order = self.get(order_id)
        new = _canonical_status(status)
        if new != order.status and new not in TRANSITIONS[order.status]:
            allowed = ", ".join(TRANSITIONS[order.status]) or "none (final state)"
            raise DomainError(
                f"cannot move {order.order_id} from {order.status} to {new}; allowed: {allowed}"
            )
        with closing(self._connect()) as db, db:
            db.execute(
                "UPDATE orders SET status = ?, updated_at = ? WHERE order_id = ?",
                (new, _now(), order.order_id),
            )
        return self.get(order.order_id)


def _canonical_status(status: str) -> str:
    for known in STATUSES:
        if known.lower() == status.strip().lower():
            return known
    raise DomainError(f"unknown status {status!r}; expected one of {', '.join(STATUSES)}")


def build_server(book: OrderBook | None = None) -> MCPServer:
    book = book or OrderBook()
    server = MCPServer(
        "switchboard-orders", instructions="Look up, create and advance customer orders."
    )
    read_only = ToolAnnotations(read_only_hint=True)

    @server.tool(annotations=read_only)
    def get_order(order_id: str) -> dict:
        """Get one order by ID, e.g. ORD001."""
        return book.get(order_id).as_dict()

    @server.tool(annotations=read_only)
    def list_orders(status: str | None = None) -> list[dict]:
        """List orders, optionally only those in one status (Pending, Processing, Shipped,
        Delivered, Cancelled, Returned)."""
        return [o.as_dict() for o in book.list(status)]

    @server.tool()
    def create_order(customer: str) -> dict:
        """Create a new Pending order for a customer."""
        return book.create(customer).as_dict()

    @server.tool(annotations=ToolAnnotations(idempotent_hint=True))
    def update_order_status(order_id: str, status: str) -> dict:
        """Move an order to a new status. Only valid moves are allowed, e.g. Shipped can become
        Delivered or Returned, but never Pending again."""
        return book.set_status(order_id, status).as_dict()

    return server
