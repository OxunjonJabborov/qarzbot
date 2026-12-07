import asyncio
from datetime import datetime, timedelta, timezone
import logging

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession

from qarzbot.models import Notification, User
from qarzbot.services import schedule_due_reminders

logger = logging.getLogger(__name__)


async def reminder_loop(
    bot: Bot, session_factory: async_sessionmaker[AsyncSession], poll_seconds: int
) -> None:
    while True:
        try:
            async with session_factory() as session, session.begin():
                await schedule_due_reminders(session)
            await deliver_pending_notifications(bot, session_factory)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Reminder worker iteration failed")
        await asyncio.sleep(poll_seconds)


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
                if user is None or not user.is_active:
                    notification.status = "FAILED"
                    notification.last_error = "Recipient is unavailable."
                    continue
                markup = None
                if notification.keyboard_type == "debt":
                    debt_id = notification.debt_id
                    markup = InlineKeyboardMarkup(
                        inline_keyboard=[
                            [
                                InlineKeyboardButton(text="Confirm", callback_data=f"debt:confirm:{debt_id}"),
                                InlineKeyboardButton(text="Reject", callback_data=f"debt:reject:{debt_id}"),
                            ],
                            [InlineKeyboardButton(text="Propose another amount", callback_data=f"debt:propose:{debt_id}")],
                        ]
                    )
                elif notification.keyboard_type == "proposal":
                    debt_id = notification.debt_id
                    markup = InlineKeyboardMarkup(
                        inline_keyboard=[[
                            InlineKeyboardButton(text="Accept", callback_data=f"proposal:accept:{debt_id}"),
                            InlineKeyboardButton(text="Reject", callback_data=f"proposal:reject:{debt_id}"),
                        ]]
                    )
                elif notification.keyboard_type == "payment":
                    payment_id = int(notification.dedupe_key.split(":")[1])
                    markup = InlineKeyboardMarkup(
                        inline_keyboard=[[
                            InlineKeyboardButton(text="Confirm", callback_data=f"payment:confirm:{payment_id}"),
                            InlineKeyboardButton(text="Reject", callback_data=f"payment:reject:{payment_id}"),
                        ]]
                    )
                await bot.send_message(user.telegram_id, notification.text, reply_markup=markup)
                notification.status = "SENT"
                notification.sent_at = datetime.now(timezone.utc)
                notification.last_error = None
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
