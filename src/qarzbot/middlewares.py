"""Access control applied to every incoming message and callback."""

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from qarzbot.models import User
from qarzbot.reminders import DeliveryWakeup

NOT_A_MEMBER_TEXT = (
    "Bu yopiq bot. Undan foydalanish uchun bot egasidan taklif havolasi oling "
    "yoki sizga qarz yozgan odamdan havola so'rang."
)


def is_start_command(event: TelegramObject) -> bool:
    return isinstance(event, Message) and (event.text or "").split(maxsplit=1)[:1] == ["/start"]


class MembershipMiddleware(BaseMiddleware):
    """Let only registered, active members reach the handlers.

    /start is the single exception: it is how an invited person registers, and
    the start handler itself refuses deactivated accounts. Services re-check
    ``is_active`` too, so a member deactivated mid-conversation is still stopped.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if is_start_command(event):
            return await handler(event, data)
        from_user = getattr(event, "from_user", None)
        if from_user is None:
            return None
        session_factory: async_sessionmaker[AsyncSession] = data["session_factory"]
        async with session_factory() as session:
            member_id = await session.scalar(
                select(User.id).where(
                    User.telegram_id == from_user.id,
                    User.is_active.is_(True),
                    User.registered_at.is_not(None),
                )
            )
        if member_id is not None:
            return await handler(event, data)
        if isinstance(event, CallbackQuery):
            await event.answer(NOT_A_MEMBER_TEXT, show_alert=True)
        elif isinstance(event, Message) and event.chat.type == "private":
            await event.answer(NOT_A_MEMBER_TEXT)
        return None


class WakeDeliveryMiddleware(BaseMiddleware):
    """After each update is handled (and its transaction committed), wake the
    delivery worker so the other person gets their message right away."""

    def __init__(self, wakeup: DeliveryWakeup) -> None:
        self.wakeup = wakeup

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        try:
            return await handler(event, data)
        finally:
            self.wakeup.wake()
