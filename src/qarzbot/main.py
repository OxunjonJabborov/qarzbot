import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from sqlalchemy import select

from qarzbot.config import Settings
from qarzbot.database import make_session_factory
from qarzbot.handlers import router
from qarzbot.models import User
from qarzbot.reminders import reminder_loop


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = Settings.from_env()
    session_factory = make_session_factory(settings.database_url)
    async with session_factory() as session, session.begin():
        owner = await session.scalar(
            select(User).where(User.telegram_id == settings.owner_telegram_id)
        )
        if owner is None:
            session.add(
                User(
                    telegram_id=settings.owner_telegram_id,
                    first_name="Bot owner",
                )
            )
    bot = Bot(token=settings.bot_token)
    dispatcher = Dispatcher(storage=MemoryStorage())
    dispatcher.include_router(router)
    dispatcher["session_factory"] = session_factory
    dispatcher["owner_telegram_id"] = settings.owner_telegram_id
    worker = asyncio.create_task(
        reminder_loop(bot, session_factory, settings.reminder_poll_seconds)
    )
    try:
        await dispatcher.start_polling(bot)
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        await bot.session.close()
        await session_factory.kw["bind"].dispose()


if __name__ == "__main__":
    asyncio.run(main())
