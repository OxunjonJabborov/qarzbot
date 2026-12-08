"""End-to-end conversations through the real dispatcher, middlewares and handlers.

Telegram is replaced by a fake session that records every API call, so these
tests show exactly what each person would see, without a network or a token.
"""

from datetime import datetime, timezone
from itertools import count

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import EditMessageText, GetMe, SendMessage, TelegramMethod
from aiogram.types import (
    CallbackQuery,
    Chat,
    Message,
    SharedUser,
    Update,
    UsersShared,
)
from aiogram.types import User as TgUser
from sqlalchemy import select

from qarzbot.main import build_dispatcher
from qarzbot.models import Debt, Notification, User

from helpers import tx

BOT_USERNAME = "qarz_test_bot"
_ids = count(1)
_dispatcher = None


class FakeTelegram(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod] = []

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if isinstance(method, GetMe):
            return TgUser(id=42, is_bot=True, first_name="Qarz", username=BOT_USERNAME)
        if isinstance(method, (SendMessage, EditMessageText)):
            return Message(
                message_id=next(_ids),
                date=datetime.now(timezone.utc),
                chat=Chat(id=method.chat_id or 0, type="private"),
                text=method.text,
            )
        return True

    async def stream_content(self, *args, **kwargs):  # pragma: no cover - not used
        raise NotImplementedError

    async def close(self) -> None:
        pass

    def texts_to(self, chat_id: int) -> list[str]:
        return [c.text for c in self.calls if isinstance(c, (SendMessage, EditMessageText)) and c.chat_id == chat_id]

    def buttons_to(self, chat_id: int) -> list[str]:
        result = []
        for call in self.calls:
            if isinstance(call, (SendMessage, EditMessageText)) and call.chat_id == chat_id:
                markup = call.reply_markup
                for row in getattr(markup, "inline_keyboard", None) or []:
                    result += [b.callback_data or b.url for b in row]
        return result

    def alerts(self) -> list[str]:
        return [c.text for c in self.calls if type(c).__name__ == "AnswerCallbackQuery" and c.text]


def tg_user(user: User | int, name: str = "X") -> TgUser:
    telegram_id = user.telegram_id if isinstance(user, User) else user
    return TgUser(id=telegram_id, is_bot=False, first_name=name)


def message(user, text=None, **extra) -> Update:
    who = tg_user(user)
    msg = Message(
        message_id=next(_ids), date=datetime.now(timezone.utc),
        chat=Chat(id=who.id, type="private"), from_user=who, text=text, **extra,
    )
    return Update(update_id=next(_ids), message=msg)


def press(user, data: str) -> Update:
    who = tg_user(user)
    shown = Message(
        message_id=next(_ids), date=datetime.now(timezone.utc), chat=Chat(id=who.id, type="private"), text="…"
    )
    return Update(
        update_id=next(_ids),
        callback_query=CallbackQuery(id=str(next(_ids)), from_user=who, chat_instance="c", data=data, message=shown),
    )


@pytest.fixture
async def run(session_factory, alice):
    global _dispatcher
    if _dispatcher is None:
        _dispatcher = build_dispatcher(session_factory, alice.telegram_id)
    _dispatcher["session_factory"] = session_factory
    _dispatcher["owner_telegram_id"] = alice.telegram_id
    telegram = FakeTelegram()
    bot = Bot(token="42:TEST", session=telegram)

    async def feed(update: Update) -> None:
        await _dispatcher.feed_update(bot, update)

    feed.telegram = telegram
    return feed


async def create_debt_via_chat(run, creator, other_id: int, other_name: str, amount: str = "100 000") -> None:
    await run(press(creator, "m:add"))
    await run(press(creator, "n:dir:lend"))
    shared = UsersShared(request_id=1, users=[SharedUser(user_id=other_id, first_name=other_name)])
    await run(message(creator, users_shared=shared))
    await run(message(creator, "Shahriyor do'stim"))
    await run(message(creator, amount))
    await run(press(creator, "n:cur:UZS"))
    await run(message(creator, "telefon uchun"))
    await run(press(creator, "n:send"))


async def test_full_flow_with_a_newcomer_who_rejects_with_a_reason(run, session_factory, alice):
    shahriyor_id = 7_100_000_001
    await create_debt_via_chat(run, alice, shahriyor_id, "Shahriyor")

    to_alice = "\n".join(run.telegram.texts_to(alice.telegram_id))
    assert "Qarz olgan: Shahriyor do'stim" in to_alice
    assert f"https://t.me/{BOT_USERNAME}?start=debt" in to_alice  # newcomer: Alice gets a link to send
    async with session_factory() as session:
        debt = await session.scalar(select(Debt))
        assert debt.status == "PENDING"
        assert await session.scalar(select(Notification)) is None  # nobody messaged before they join

    # Shahriyor opens the link and presses Start
    await run(message(shahriyor_id, "/start debt"))
    assert any("100 000 so'm" in t for t in run.telegram.texts_to(shahriyor_id))
    assert f"d:no:{debt.id}" in run.telegram.buttons_to(shahriyor_id)
    assert not any("Shahriyor do'stim" in t for t in run.telegram.texts_to(shahriyor_id))  # alias stays private

    # He rejects: a reason is required
    await run(press(shahriyor_id, f"d:no:{debt.id}"))
    await run(message(shahriyor_id, "yo"))  # too short
    assert "Sababini yozing" in run.telegram.texts_to(shahriyor_id)[-1]
    await run(message(shahriyor_id, "Men 50 ming olganman"))

    async with session_factory() as session:
        debt = await session.get(Debt, debt.id)
        assert (debt.status, debt.decision_reason) == ("REJECTED", "Men 50 ming olganman")
        note = await session.scalar(select(Notification).where(Notification.recipient_id == alice.id))
        assert "Men 50 ming olganman" in note.text


async def test_member_confirms_and_repays_through_buttons(run, session_factory, alice, bob):
    await create_debt_via_chat(run, alice, bob.telegram_id, "Bob", "500000")
    async with session_factory() as session:
        debt = await session.scalar(select(Debt))
        request = await session.scalar(select(Notification).where(Notification.recipient_id == bob.id))
        assert request.keyboard_type == "debt"  # a member gets the request directly

    await run(press(bob, f"d:ok:{debt.id}"))
    await run(press(bob, f"pay:new:{debt.id}"))
    await run(message(bob, "200 000"))
    async with session_factory() as session:
        payment_note = await session.scalar(
            select(Notification).where(Notification.keyboard_type == "payment")
        )
    await run(press(alice, f"pay:ok:{payment_note.ref_id}"))
    async with session_factory() as session:
        from qarzbot.services import outstanding_balance

        debt = await session.get(Debt, debt.id)
        assert debt.status == "ACTIVE"
        assert await outstanding_balance(session, debt) == 300000


async def test_strangers_are_turned_away(run, session_factory):
    stranger = 7_100_000_999
    await run(message(stranger, "/start"))
    await run(press(stranger, "m:add"))
    await run(message(stranger, "salom"))
    assert all("yopiq bot" in t for t in run.telegram.texts_to(stranger))
    assert run.telegram.alerts() and "yopiq bot" in run.telegram.alerts()[0]
    async with session_factory() as session:
        assert await session.scalar(select(User).where(User.telegram_id == stranger)) is None


async def test_forged_button_on_someone_elses_debt(run, session_factory, alice, bob, carol):
    await create_debt_via_chat(run, alice, bob.telegram_id, "Bob")
    async with session_factory() as session:
        debt = await session.scalar(select(Debt))
    await run(press(carol, f"d:ok:{debt.id}"))
    await run(press(carol, f"d:open:{debt.id}"))
    await run(press(carol, "n:pick:999"))
    async with session_factory() as session:
        assert (await session.get(Debt, debt.id)).status == "PENDING"
    assert not run.telegram.texts_to(carol.telegram_id)  # Carol saw nothing about it


async def test_double_tap_on_send_creates_one_debt(run, session_factory, alice, bob):
    await create_debt_via_chat(run, alice, bob.telegram_id, "Bob")
    await run(press(alice, "n:send"))
    async with session_factory() as session:
        assert len(list(await session.scalars(select(Debt)))) == 1
    assert any("eskirgan" in a for a in run.telegram.alerts())


async def test_creator_cancels_and_newcomer_is_then_not_registered(run, session_factory, alice):
    newcomer = 7_100_000_002
    await create_debt_via_chat(run, alice, newcomer, "Yangi")
    async with session_factory() as session:
        debt = await session.scalar(select(Debt))
    await run(press(alice, f"d:cancel:{debt.id}"))
    await run(press(alice, f"d:cancelyes:{debt.id}"))
    await run(message(newcomer, "/start debt"))
    assert any("yopiq bot" in t for t in run.telegram.texts_to(newcomer))
    async with session_factory() as session:
        assert (await session.get(Debt, debt.id)).status == "CANCELLED"


async def test_cancel_button_in_the_middle_of_a_new_debt(run, session_factory, alice):
    await run(press(alice, "m:add"))
    await run(press(alice, "n:dir:lend"))
    await run(message(alice, "❌ Bekor qilish"))
    assert "Bekor qilindi." in run.telegram.texts_to(alice.telegram_id)
    await run(message(alice, "100000"))  # no longer inside the form
    async with session_factory() as session:
        assert await session.scalar(select(Debt)) is None
