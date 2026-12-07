"""Shared API fixtures for the test suite.

Environment variables are pinned before any project import so that
``core.config`` is built from a throw-away location instead of the real
``data/`` directory.  Task 13 extends this file with seeding helpers.
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("BOT_API_KEY", "test-key")
os.environ.setdefault("DATA_DIR", "/tmp/timesync-test-data")
os.environ.setdefault("DB_DIR", "/tmp/timesync-test-data")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from server.api.server import create_app
from server.database.repositories import DatabaseManager


@pytest.fixture
def db(tmp_path):
    manager = DatabaseManager(str(tmp_path / "api.db"))
    manager.create_db_and_tables()
    return manager


@pytest.fixture
def app(db):
    return create_app(db)


@pytest_asyncio.fixture
async def app_client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
