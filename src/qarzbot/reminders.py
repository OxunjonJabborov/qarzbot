import asyncio
from datetime import datetime, timedelta, timezone
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession

from qarzbot import keyboards
from qarzbot.models import Notification, User
from qarzbot.services import schedule_due_reminders

logger = logging.getLogger(__name__)


class DeliveryWakeup:
    """Lets handlers ask the worker to send queued messages now instead of at the next poll.

    The queue in the database stays the source of truth: if a wake-up is missed
    (or the process restarts), the regular poll still delivers everything.
    """

    def __init__(self) -> None:
        self._event = asyncio.Event()

    def wake(self) -> None:
        self._event.set()

    async def wait(self, timeout: float) -> bool:
        """Wait for a wake-up or the timeout. True if woken."""
        try:
            await asyncio.wait_for(self._event.wait(), timeout)
            return True
        except TimeoutError:
            return False
        finally:
            self._event.clear()


async def reminder_loop(
    bot: Bot,
    session_factory: async_sessionmaker[AsyncSession],
    poll_seconds: int,
    wakeup: DeliveryWakeup | None = None,
) -> None:
    wakeup = wakeup or DeliveryWakeup()
    while True:
        try:
            async with session_factory() as session, session.begin():
                await schedule_due_reminders(session)
            await deliver_pending_notifications(bot, session_factory)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Reminder worker iteration failed")
        await wakeup.wait(poll_seconds)


async def deliver_pending_notifications(
    bot: Bot, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session, session.begin():
        rows = await session.scalars(
            select(Notification)
            .where(
                Notification.status == "PENDING",
                Notification.next_attempt_at <= datetime.now(timezone.utc),
            )
            .order_by(Notification.created_at)
            .limit(50)
            .with_for_update(skip_locked=True)
        )
        for notification in rows:
            try:
                user = await session.get(User, notification.recipient_id)
                if user is None or not user.is_member:
                    notification.status = "FAILED"
                    notification.last_error = "Recipient is not an active member."
                    continue
                markup = keyboards.for_notification(
                    notification.keyboard_type, notification.debt_id, notification.ref_id
                )
                await bot.send_message(user.telegram_id, notification.text, reply_markup=markup)
                notification.status = "SENT"
                notification.sent_at = datetime.now(timezone.utc)
                notification.last_error = None
            except TelegramForbiddenError as error:
                # The member blocked the bot: retrying cannot help, and we must not keep trying.
                notification.status = "FAILED"
                notification.attempts += 1
                notification.last_error = str(error)[:500]
                logger.info("Notification %s not delivered: recipient blocked the bot", notification.id)
            except Exception as error:
                notification.attempts += 1
                notification.last_error = str(error)[:500]
                if notification.attempts >= 8:
                    notification.status = "FAILED"
                else:
                    notification.next_attempt_at = datetime.now(timezone.utc) + timedelta(
                        seconds=min(3600, 30 * (2 ** notification.attempts))
                    )
                logger.warning("Notification %s delivery failed", notification.id, exc_info=True)
