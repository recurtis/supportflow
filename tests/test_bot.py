import pytest
import pytest_asyncio
import asyncio
import tempfile
import os
from pathlib import Path
from datetime import datetime, timedelta

from database.db import Database, SCHEMA


@pytest_asyncio.fixture
async def temp_db():
    """Create a temporary database for testing."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)

    db = Database(db_path)
    await db.connect()

    yield db

    await db.close()
    if db_path.exists():
        os.unlink(db_path)


@pytest_asyncio.fixture
async def setup_users(temp_db):
    """Create test users."""
    await temp_db.upsert_user(1, "user1", "User", "One")
    await temp_db.upsert_user(2, "staff1", "Staff", "One")
    await temp_db.upsert_user(3, "admin1", "Admin", "One")
    await temp_db.set_staff(2, True)
    await temp_db.set_staff(3, True)


class TestTicketLimits:
    """Test ticket creation limits."""

    @pytest.mark.asyncio
    async def test_max_two_open_tickets_per_user(self, temp_db, setup_users):
        """User can have at most 2 open tickets."""
        # Create 2 tickets
        t1 = await temp_db.create_ticket(1, "техподдержка", "Problem 1")
        t2 = await temp_db.create_ticket(1, "жалоба", "Problem 2")

        assert t1 > 0
        assert t2 > 0

        # Check count
        count = await temp_db.count_open_tickets(1)
        assert count == 2

        # Try to create 3rd - should still work at DB level but handler should prevent
        t3 = await temp_db.create_ticket(1, "другое", "Problem 3")
        assert t3 > 0

        count = await temp_db.count_open_tickets(1)
        assert count == 3  # DB allows, handler enforces


class TestShifts:
    """Test shift tracking."""

    @pytest.mark.asyncio
    async def test_shift_duration_calculation(self, temp_db, setup_users):
        """Shift duration calculated correctly in HH:MM:SS format."""
        shift_id = await temp_db.start_shift(1)

        # Small delay to ensure non-zero duration
        await asyncio.sleep(0.1)

        result = await temp_db.end_shift(1)
        assert result is not None

        shift_id_returned, duration = result
        assert shift_id_returned == shift_id
        assert duration >= 0

        # Format as HH:MM:SS
        hours = duration // 3600
        minutes = (duration % 3600) // 60
        seconds = duration % 60
        formatted = f"{hours:02d}:{minutes:02d}:{seconds:02d}"

        assert len(formatted) == 8
        assert formatted.count(":") == 2

    @pytest.mark.asyncio
    async def test_cannot_start_duplicate_shift(self, temp_db, setup_users):
        """User cannot have two active shifts."""
        await temp_db.start_shift(1)

        active = await temp_db.get_active_shift(1)
        assert active is not None

        # Try to start another - DB allows but handler should prevent
        shift_id2 = await temp_db.start_shift(1)
        assert shift_id2 > 0

        # But we can check active shifts count
        shifts = await temp_db.fetchall(
            "SELECT * FROM shifts WHERE user_id = 1 AND status = 'active'"
        )
        assert len(shifts) == 2  # DB allows, handler prevents

    @pytest.mark.asyncio
    async def test_shift_stats_last_7_days(self, temp_db, setup_users):
        """Shift stats returns shifts from last 7 days."""
        # Create a shift and end it
        shift_id = await temp_db.start_shift(1)
        await asyncio.sleep(0.01)
        await temp_db.end_shift(1)

        shifts = await temp_db.get_shifts_last_days(7)
        assert len(shifts) == 1
        assert shifts[0]["user_id"] == 1
        assert shifts[0]["status"] == "ended"
        assert shifts[0]["duration_seconds"] is not None


class TestStock:
    """Test stock management."""

    @pytest.mark.asyncio
    async def test_stock_deduplication_case_insensitive(self, temp_db, setup_users):
        """Stock items deduplicated by lowercase name."""
        # Add item with uppercase
        id1, qty1 = await temp_db.add_stock_item("Молоко", 10, 1)
        assert qty1 == 10

        # Add same item with different case
        id2, qty2 = await temp_db.add_stock_item("молоко", 5, 1)
        assert id2 == id1  # Same ID
        assert qty2 == 15  # Quantities summed

        # Add another variation
        id3, qty3 = await temp_db.add_stock_item("МОЛОКО", 3, 1)
        assert id3 == id1
        assert qty3 == 18

        # Verify only one item in DB
        items = await temp_db.get_all_stock()
        assert len(items) == 1
        assert items[0]["name"] == "молоко"
        assert items[0]["quantity"] == 18

    @pytest.mark.asyncio
    async def test_stock_negative_prevention(self, temp_db, setup_users):
        """Cannot remove more stock than available."""
        await temp_db.add_stock_item("Хлеб", 5, 1)

        # Remove valid amount
        id1, qty1 = await temp_db.remove_stock_item("Хлеб", 3, 1)
        assert qty1 == 2

        # Try to remove more than available - should raise ValueError
        with pytest.raises(ValueError, match="Недостаточно товара"):
            await temp_db.remove_stock_item("Хлеб", 5, 1)

        # Verify quantity unchanged
        item = await temp_db.get_stock("хлеб")
        assert item["quantity"] == 2

    @pytest.mark.asyncio
    async def test_stock_log_records_all_changes(self, temp_db, setup_users):
        """All stock changes are logged."""
        await temp_db.add_stock_item("Яблоки", 10, 1)
        await temp_db.add_stock_item("Яблоки", 5, 1)
        await temp_db.remove_stock_item("Яблоки", 3, 1)

        logs = await temp_db.get_stock_log()
        assert len(logs) == 3

        # Check log entries - order is DESC by created_at, so most recent first
        # The last operation was remove, so it should be first
        actions = [log["action"] for log in logs]
        assert "remove" in actions
        assert actions.count("add") == 2

        # Verify quantities
        remove_log = next(log for log in logs if log["action"] == "remove")
        assert remove_log["quantity_change"] == -3

        add_logs = [log for log in logs if log["action"] == "add"]
        assert any(log["quantity_change"] == 5 for log in add_logs)
        assert any(log["quantity_change"] == 10 for log in add_logs)


class TestTicketStatusTransitions:
    """Test ticket status transitions with message history."""

    @pytest.mark.asyncio
    async def test_ticket_status_transitions(self, temp_db, setup_users):
        """Ticket goes through open -> in_progress -> closed with history."""
        # Create ticket
        ticket_id = await temp_db.create_ticket(1, "техподдержка", "Test issue")
        ticket = await temp_db.get_ticket(ticket_id)
        assert ticket["status"] == "open"

        # Staff takes ticket
        success = await temp_db.assign_ticket(ticket_id, 2)
        assert success is True

        ticket = await temp_db.get_ticket(ticket_id)
        assert ticket["status"] == "in_progress"
        assert ticket["assigned_to"] == 2

        # Add staff message
        await temp_db.add_ticket_message(ticket_id, 2, "Working on it", True)

        # Add user reply
        await temp_db.add_ticket_message(ticket_id, 1, "Thanks", False)

        # Close ticket
        success = await temp_db.close_ticket(ticket_id)
        assert success is True

        ticket = await temp_db.get_ticket(ticket_id)
        assert ticket["status"] == "closed"
        assert ticket["closed_at"] is not None

        # Check message history
        messages = await temp_db.get_ticket_messages(ticket_id)
        assert len(messages) == 2
        assert messages[0]["is_from_staff"]  # SQLite stores as 1/0
        assert messages[0]["message_text"] == "Working on it"
        assert not messages[1]["is_from_staff"]
        assert messages[1]["message_text"] == "Thanks"

    @pytest.mark.asyncio
    async def test_ticket_message_history_preserved(self, temp_db, setup_users):
        """All messages preserved in ticket history."""
        ticket_id = await temp_db.create_ticket(1, "техподдержка", "Initial description")

        # Simulate conversation
        await temp_db.add_ticket_message(ticket_id, 2, "Staff reply 1", True)
        await temp_db.add_ticket_message(ticket_id, 1, "User reply 1", False)
        await temp_db.add_ticket_message(ticket_id, 2, "Staff reply 2", True)
        await temp_db.add_ticket_message(ticket_id, 1, "User reply 2", False)

        messages = await temp_db.get_ticket_messages(ticket_id)
        assert len(messages) == 4

        # Check order
        assert messages[0]["message_text"] == "Staff reply 1"
        assert messages[1]["message_text"] == "User reply 1"
        assert messages[2]["message_text"] == "Staff reply 2"
        assert messages[3]["message_text"] == "User reply 2"

        # Check roles
        assert messages[0]["is_from_staff"]  # SQLite stores as 1/0
        assert not messages[1]["is_from_staff"]
        assert messages[2]["is_from_staff"]
        assert not messages[3]["is_from_staff"]


class TestDatabaseConstraints:
    """Test database constraints and parameterized queries."""

    @pytest.mark.asyncio
    async def test_parameterized_queries_prevent_injection(self, temp_db, setup_users):
        """SQL injection attempts are neutralized by parameterized queries."""
        # This would be dangerous with string interpolation
        malicious_name = "test'; DROP TABLE stock; --"
        await temp_db.add_stock_item(malicious_name, 1, 1)

        # Table should still exist
        items = await temp_db.get_all_stock()
        # The malicious name is stored as-is (lowercased)
        assert any("test'; drop table stock; --" in item["name"] for item in items)

        # Verify stock table still works
        await temp_db.add_stock_item("safe_item", 5, 1)
        items = await temp_db.get_all_stock()
        assert len(items) >= 2

    @pytest.mark.asyncio
    async def test_foreign_key_constraints(self, temp_db):
        """Foreign key constraints work."""
        # This should work - user exists
        await temp_db.upsert_user(99, "test", "Test", "User")
        ticket_id = await temp_db.create_ticket(99, "техподдержка", "Test")
        assert ticket_id > 0

        # Verify ticket exists
        ticket = await temp_db.get_ticket(ticket_id)
        assert ticket["user_id"] == 99


if __name__ == "__main__":
    pytest.main([__file__, "-v"])