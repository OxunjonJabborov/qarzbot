from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from qarzbot.models import Debt, User
from qarzbot.services import create_debt, decide_debt, remember_contact

T = TypeVar("T")


async def tx(
    session_factory: async_sessionmaker[AsyncSession],
    fn: Callable[..., Awaitable[T]],
    *args: Any,
    **kwargs: Any,
) -> T:
    """Run one service call in its own committed transaction, like a handler does."""
    async with session_factory() as session, session.begin():
        return await fn(session, *args, **kwargs)


async def pick(session_factory, owner: User, other: User, alias: str | None = None) -> User:
    """`owner` picks `other` from their Telegram contacts."""
    return await tx(session_factory, remember_contact, owner, other.telegram_id, other.first_name, alias)


async def pending_debt(
    session_factory, creator: User, other: User, amount: str = "500000", creator_is_creditor: bool = True,
    currency: str = "UZS", description: str = "",
) -> Debt:
    picked = await pick(session_factory, creator, other)
    return await tx(
        session_factory, create_debt, creator, picked.id, amount, currency, description, creator_is_creditor
    )


async def active_debt(session_factory, creditor: User, debtor: User, amount: str = "500000") -> Debt:
    debt = await pending_debt(session_factory, creditor, debtor, amount)
    return await tx(session_factory, decide_debt, debtor, debt.id, "confirm")
