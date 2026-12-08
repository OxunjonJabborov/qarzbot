import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from qarzbot.config import Settings
from qarzbot.database import make_session_factory
from qarzbot.handlers import router
from qarzbot.middlewares import MembershipMiddleware, WakeDeliveryMiddleware
from qarzbot.models import User, utcnow
from qarzbot.reminders import DeliveryWakeup, reminder_loop


def build_dispatcher(
    session_factory: async_sessionmaker[AsyncSession],
    owner_telegram_id: int,
    wakeup: DeliveryWakeup | None = None,
) -> Dispatcher:
    """Wire middlewares and handlers. The handlers' router can be attached only once per process."""
    dispatcher = Dispatcher(storage=MemoryStorage())
    if wakeup is not None:
        dispatcher.update.outer_middleware(WakeDeliveryMiddleware(wakeup))
    membership = MembershipMiddleware()
    dispatcher.message.outer_middleware(membership)
    dispatcher.callback_query.outer_middleware(membership)
    dispatcher.include_router(router)
    dispatcher["session_factory"] = session_factory
    dispatcher["owner_telegram_id"] = owner_telegram_id
    return dispatcher


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = Settings.from_env()
    # The schema is managed by Alembic: run `alembic upgrade head` before starting the bot.
    session_factory = make_session_factory(settings.database_url)
    async with session_factory() as session, session.begin():
        owner = await session.scalar(
            select(User).where(User.telegram_id == settings.owner_telegram_id)
        )
        if owner is not None and owner.registered_at is None:
            owner.registered_at = utcnow()
        if owner is None:
            session.add(
                User(
                    telegram_id=settings.owner_telegram_id,
                    first_name="Bot egasi",
                    registered_at=utcnow(),
                )
            )
    bot = Bot(token=settings.bot_token)
    wakeup = DeliveryWakeup()
    dispatcher = build_dispatcher(session_factory, settings.owner_telegram_id, wakeup)
    worker = asyncio.create_task(
        reminder_loop(bot, session_factory, settings.reminder_poll_seconds, wakeup)
    )
    try:
        await dispatcher.start_polling(bot)
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        await bot.session.close()
        await session_factory.kw["bind"].dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logging.getLogger(__name__).info("Bot stopped.")
