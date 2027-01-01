import aiosqlite
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator, List, Optional, Tuple, Any
from datetime import datetime

from config import get_settings


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    last_name TEXT,
    is_staff BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    assigned_to INTEGER,
    log_message_id INTEGER,
    log_chat_id INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    closed_at TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(user_id),
    FOREIGN KEY (assigned_to) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS ticket_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    message_text TEXT NOT NULL,
    is_from_staff BOOLEAN NOT NULL,
    telegram_message_id INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (ticket_id) REFERENCES tickets(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS shifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    started_at TIMESTAMP NOT NULL,
    ended_at TIMESTAMP,
    duration_seconds INTEGER,
    status TEXT NOT NULL DEFAULT 'active',
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS stock (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    quantity INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS stock_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    quantity_change INTEGER NOT NULL,
    quantity_before INTEGER NOT NULL,
    quantity_after INTEGER NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (stock_id) REFERENCES stock(id),
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE INDEX IF NOT EXISTS idx_tickets_user_status ON tickets(user_id, status);
CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status);
CREATE INDEX IF NOT EXISTS idx_shifts_user_status ON shifts(user_id, status);
CREATE INDEX IF NOT EXISTS idx_stock_name ON stock(name);
"""


class Database:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._pool: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self._pool = await aiosqlite.connect(self.db_path)
        self._pool.row_factory = aiosqlite.Row
        await self._pool.executescript(SCHEMA)
        await self._pool.commit()

    async def close(self) -> None:
        if self._pool:
            await self._pool.close()
            self._pool = None

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[aiosqlite.Connection, None]:
        if not self._pool:
            raise RuntimeError("Database not connected")
        async with self._pool.transaction() as conn:
            yield conn

    async def execute(self, query: str, params: Tuple = ()) -> aiosqlite.Cursor:
        if not self._pool:
            raise RuntimeError("Database not connected")
        return await self._pool.execute(query, params)

    async def fetchone(self, query: str, params: Tuple = ()) -> Optional[aiosqlite.Row]:
        cursor = await self.execute(query, params)
        return await cursor.fetchone()

    async def fetchall(self, query: str, params: Tuple = ()) -> List[aiosqlite.Row]:
        cursor = await self.execute(query, params)
        return await cursor.fetchall()

    # User methods
    async def upsert_user(
        self, user_id: int, username: str | None, first_name: str | None, last_name: str | None
    ) -> None:
        await self.execute(
            """
            INSERT INTO users (user_id, username, first_name, last_name)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                first_name = excluded.first_name,
                last_name = excluded.last_name
            """,
            (user_id, username, first_name, last_name),
        )
        await self._pool.commit()

    async def set_staff(self, user_id: int, is_staff: bool) -> None:
        await self.execute(
            "UPDATE users SET is_staff = ? WHERE user_id = ?", (is_staff, user_id)
        )
        await self._pool.commit()

    async def is_staff(self, user_id: int) -> bool:
        row = await self.fetchone("SELECT is_staff FROM users WHERE user_id = ?", (user_id,))
        return bool(row and row["is_staff"])

    async def get_user(self, user_id: int) -> Optional[aiosqlite.Row]:
        return await self.fetchone("SELECT * FROM users WHERE user_id = ?", (user_id,))

    # Ticket methods
    async def count_open_tickets(self, user_id: int) -> int:
        row = await self.fetchone(
            "SELECT COUNT(*) as cnt FROM tickets WHERE user_id = ? AND status = 'open'",
            (user_id,),
        )
        return row["cnt"] if row else 0

    async def create_ticket(
        self, user_id: int, category: str, description: str
    ) -> int:
        cursor = await self.execute(
            """
            INSERT INTO tickets (user_id, category, description, status)
            VALUES (?, ?, ?, 'open')
            """,
            (user_id, category, description),
        )
        await self._pool.commit()
        return cursor.lastrowid

    async def get_ticket(self, ticket_id: int) -> Optional[aiosqlite.Row]:
        return await self.fetchone("SELECT * FROM tickets WHERE id = ?", (ticket_id,))

    async def get_user_tickets(self, user_id: int, status: str | None = None) -> List[aiosqlite.Row]:
        if status:
            return await self.fetchall(
                "SELECT * FROM tickets WHERE user_id = ? AND status = ? ORDER BY created_at DESC",
                (user_id, status),
            )
        return await self.fetchall(
            "SELECT * FROM tickets WHERE user_id = ? ORDER BY created_at DESC", (user_id,)
        )

    async def get_open_tickets(self) -> List[aiosqlite.Row]:
        return await self.fetchall(
            "SELECT * FROM tickets WHERE status = 'open' ORDER BY created_at ASC"
        )

    async def assign_ticket(self, ticket_id: int, staff_id: int) -> bool:
        cursor = await self.execute(
            """
            UPDATE tickets SET assigned_to = ?, status = 'in_progress', updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND status = 'open'
            """,
            (staff_id, ticket_id),
        )
        await self._pool.commit()
        return cursor.rowcount > 0

    async def update_ticket_log_info(
        self, ticket_id: int, log_message_id: int, log_chat_id: int
    ) -> None:
        await self.execute(
            "UPDATE tickets SET log_message_id = ?, log_chat_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (log_message_id, log_chat_id, ticket_id),
        )
        await self._pool.commit()

    async def close_ticket(self, ticket_id: int) -> bool:
        cursor = await self.execute(
            """
            UPDATE tickets SET status = 'closed', closed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND status IN ('open', 'in_progress')
            """,
            (ticket_id,),
        )
        await self._pool.commit()
        return cursor.rowcount > 0

    async def add_ticket_message(
        self,
        ticket_id: int,
        user_id: int,
        message_text: str,
        is_from_staff: bool,
        telegram_message_id: int | None = None,
    ) -> int:
        cursor = await self.execute(
            """
            INSERT INTO ticket_messages (ticket_id, user_id, message_text, is_from_staff, telegram_message_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (ticket_id, user_id, message_text, is_from_staff, telegram_message_id),
        )
        await self._pool.commit()
        return cursor.lastrowid

    async def get_ticket_messages(self, ticket_id: int) -> List[aiosqlite.Row]:
        return await self.fetchall(
            """
            SELECT tm.*, u.username, u.first_name, u.last_name
            FROM ticket_messages tm
            JOIN users u ON tm.user_id = u.user_id
            WHERE tm.ticket_id = ?
            ORDER BY tm.created_at ASC
            """,
            (ticket_id,),
        )

    # Shift methods
    async def start_shift(self, user_id: int) -> int:
        cursor = await self.execute(
            """
            INSERT INTO shifts (user_id, started_at, status)
            VALUES (?, CURRENT_TIMESTAMP, 'active')
            """,
            (user_id,),
        )
        await self._pool.commit()
        return cursor.lastrowid

    async def get_active_shift(self, user_id: int) -> Optional[aiosqlite.Row]:
        return await self.fetchone(
            "SELECT * FROM shifts WHERE user_id = ? AND status = 'active'", (user_id,)
        )

    async def end_shift(self, user_id: int) -> Optional[Tuple[int, int]]:
        """Returns (shift_id, duration_seconds) or None"""
        shift = await self.get_active_shift(user_id)
        if not shift:
            return None

        started_at = datetime.fromisoformat(shift["started_at"])
        ended_at = datetime.now()
        duration = int((ended_at - started_at).total_seconds())

        await self.execute(
            """
            UPDATE shifts SET ended_at = CURRENT_TIMESTAMP, duration_seconds = ?, status = 'ended'
            WHERE id = ?
            """,
            (duration, shift["id"]),
        )
        await self._pool.commit()
        return (shift["id"], duration)

    async def get_shifts_last_days(self, days: int = 7) -> List[aiosqlite.Row]:
        return await self.fetchall(
            """
            SELECT s.*, u.username, u.first_name, u.last_name
            FROM shifts s
            JOIN users u ON s.user_id = u.user_id
            WHERE s.started_at >= datetime('now', ? || ' days') AND s.status = 'ended'
            ORDER BY s.started_at DESC
            """,
            (f"-{days}",),
        )

    # Stock methods
    async def get_stock(self, name: str) -> Optional[aiosqlite.Row]:
        return await self.fetchone("SELECT * FROM stock WHERE name = ?", (name.lower(),))

    async def get_all_stock(self) -> List[aiosqlite.Row]:
        return await self.fetchall("SELECT * FROM stock ORDER BY name ASC")

    async def add_stock_item(self, name: str, quantity: int, user_id: int) -> Tuple[int, int]:
        """Returns (stock_id, new_quantity)"""
        name_lower = name.lower()
        existing = await self.get_stock(name_lower)
        if existing:
            new_qty = existing["quantity"] + quantity
            await self.execute(
                "UPDATE stock SET quantity = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (new_qty, existing["id"]),
            )
            await self._log_stock_change(existing["id"], user_id, "add", quantity, existing["quantity"], new_qty)
            await self._pool.commit()
            return (existing["id"], new_qty)
        else:
            cursor = await self.execute(
                "INSERT INTO stock (name, quantity) VALUES (?, ?)",
                (name_lower, quantity),
            )
            await self._log_stock_change(cursor.lastrowid, user_id, "add", quantity, 0, quantity)
            await self._pool.commit()
            return (cursor.lastrowid, quantity)

    async def remove_stock_item(self, name: str, quantity: int, user_id: int) -> Tuple[int, int]:
        """Returns (stock_id, new_quantity). Raises ValueError if not enough stock."""
        name_lower = name.lower()
        existing = await self.get_stock(name_lower)
        if not existing:
            raise ValueError(f"Товар '{name}' не найден на складе")
        if existing["quantity"] < quantity:
            raise ValueError(f"Недостаточно товара '{name}': есть {existing['quantity']}, нужно {quantity}")

        new_qty = existing["quantity"] - quantity
        await self.execute(
            "UPDATE stock SET quantity = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (new_qty, existing["id"]),
        )
        await self._log_stock_change(existing["id"], user_id, "remove", -quantity, existing["quantity"], new_qty)
        await self._pool.commit()
        return (existing["id"], new_qty)

    async def _log_stock_change(
        self, stock_id: int, user_id: int, action: str, qty_change: int, qty_before: int, qty_after: int
    ) -> None:
        await self.execute(
            """
            INSERT INTO stock_log (stock_id, user_id, action, quantity_change, quantity_before, quantity_after)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (stock_id, user_id, action, qty_change, qty_before, qty_after),
        )

    async def get_stock_log(self, stock_id: int | None = None, limit: int = 50) -> List[aiosqlite.Row]:
        if stock_id:
            return await self.fetchall(
                """
                SELECT sl.*, u.username, u.first_name, u.last_name, s.name as stock_name
                FROM stock_log sl
                JOIN users u ON sl.user_id = u.user_id
                JOIN stock s ON sl.stock_id = s.id
                WHERE sl.stock_id = ?
                ORDER BY sl.created_at DESC
                LIMIT ?
                """,
                (stock_id, limit),
            )
        return await self.fetchall(
            """
            SELECT sl.*, u.username, u.first_name, u.last_name, s.name as stock_name
            FROM stock_log sl
            JOIN users u ON sl.user_id = u.user_id
            JOIN stock s ON sl.stock_id = s.id
            ORDER BY sl.created_at DESC
            LIMIT ?
            """,
            (limit,),
        )


db: Database | None = None


async def get_db() -> Database:
    global db
    if db is None:
        settings = get_settings()
        db = Database(settings.db_path_obj)
        await db.connect()
    return db


async def close_db() -> None:
    global db
    if db:
        await db.close()
        db = None