"""Shared fixtures.

Tests run on in-memory SQLite by default. Set TEST_DATABASE_URL to a PostgreSQL
URL (postgresql+asyncpg://...) to also run the row-locking / concurrency tests;
every table is dropped and recreated there, so never point it at real data.
"""

import os
from collections.abc import AsyncIterator
from itertools import count

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from qarzbot.models import Base, User, utcnow

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "").strip()
_telegram_ids = count(5_000_000_001)  # above 2**31, like many real Telegram IDs


@pytest.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    if TEST_DATABASE_URL:
        engine = create_async_engine(TEST_DATABASE_URL)
    else:
        engine = create_async_engine(
            "sqlite+aiosqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def make_user(session_factory: async_sessionmaker[AsyncSession]):
    async def _make_user(name: str, *, is_active: bool = True, registered: bool = True) -> User:
        async with session_factory() as session, session.begin():
            user = User(
                telegram_id=next(_telegram_ids),
                first_name=name,
                is_active=is_active,
                registered_at=utcnow() if registered else None,
            )
            session.add(user)
        return user

    return _make_user


@pytest.fixture
async def alice(make_user) -> User:
    return await make_user("Alice")


@pytest.fixture
async def bob(make_user) -> User:
    return await make_user("Bob")


@pytest.fixture
async def carol(make_user) -> User:
    return await make_user("Carol")


requires_postgres = pytest.mark.skipif(
    not TEST_DATABASE_URL.startswith("postgresql"),
    reason="needs TEST_DATABASE_URL pointing at PostgreSQL (row locks)",
)
