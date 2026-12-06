import pytest
from backend.database.db import init_db


@pytest.fixture(scope="session", autouse=True)
def setup_test_database():
    """Ensure SQLite tables and seed data exist even when TestClient is used without context manager."""
    init_db()
