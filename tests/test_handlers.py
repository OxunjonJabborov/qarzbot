"""Handler and view tests with lightweight fake Telegram objects."""

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.types import Chat, Message
from aiogram.types import User as TgUser
from sqlalchemy import select

from qarzbot.handlers import callback_entity_id, pay_command
from qarzbot.middlewares import MembershipMiddleware
from qarzbot.models import Notification, Payment
from qarzbot.services import DomainError, create_payment, propose_amount, propose_correction
from qarzbot.views import debt_card

from helpers import active_debt, pending_debt, pick, tx


def fake_message(user, text):
    return SimpleNamespace(
        text=text,
        from_user=SimpleNamespace(id=user.telegram_id),
        chat=SimpleNamespace(type="private"),
        answer=AsyncMock(),
    )


async def test_pay_command_creates_payment_and_notifies_other_party(session_factory, alice, bob):
    """Regression: /pay used to crash with TypeError and never record anything."""
    debt = await active_debt(session_factory, alice, bob, "500000")
    await pick(session_factory, bob, alice, alias="Alisa opa")
    message = fake_message(bob, f"/pay {debt.id} 200 000")
    await pay_command(message, session_factory)

    reply = message.answer.await_args.args[0]
    assert "Alisa opa" in reply
    async with session_factory() as session:
        payment = await session.scalar(select(Payment))
        assert payment.amount == Decimal("200000.00")
        assert payment.status == "PENDING"
        notification = await session.scalar(select(Notification).where(Notification.keyboard_type == "payment"))
        assert notification.recipient_id == alice.id
        assert notification.ref_id == payment.id


@pytest.mark.parametrize("text", ["/pay 1 abc", "/pay 1 -5", "/pay 1 0", "/pay 1 1,5"])
async def test_pay_command_invalid_amount_gives_readable_error(session_factory, alice, bob, text):
    await active_debt(session_factory, alice, bob, "100")
    message = fake_message(bob, text)
    await pay_command(message, session_factory)
    reply = message.answer.await_args.args[0]
    assert "ConversionSyntax" not in reply and "Traceback" not in reply
    assert "umma" in reply  # "Summa ..." explanation in Uzbek


async def test_pay_command_by_outsider_is_refused(session_factory, alice, bob, carol):
    debt = await active_debt(session_factory, alice, bob, "100")
    message = fake_message(carol, f"/pay {debt.id} 10")
    await pay_command(message, session_factory)
    async with session_factory() as session:
        assert await session.scalar(select(Payment)) is None


@pytest.mark.parametrize(
    ("data", "valid"),
    [("d:ok:12", True), ("d:ok:", False), ("d:ok:-1", False),
     ("d:ok:1e5", False), ("d:ok:" + "9" * 40, False), (None, False)],
)
def test_callback_entity_id(data, valid):
    callback = SimpleNamespace(data=data)
    if valid:
        assert callback_entity_id(callback) == 12
    else:
        with pytest.raises(DomainError):
            callback_entity_id(callback)


# --- membership middleware -----------------------------------------------------


def tg_message(telegram_id, text, chat_type="private"):
    return Message(
        message_id=1,
        date=datetime.now(timezone.utc),
        chat=Chat(id=telegram_id, type=chat_type),
        from_user=TgUser(id=telegram_id, is_bot=False, first_name="X"),
        text=text,
    )


async def run_middleware(session_factory, event):
    handler = AsyncMock(return_value="handled")
    result = await MembershipMiddleware()(handler, event, {"session_factory": session_factory})
    return handler, result


async def test_middleware_lets_active_members_through(session_factory, alice):
    handler, result = await run_middleware(session_factory, tg_message(alice.telegram_id, "/menu"))
    handler.assert_awaited_once()
    assert result == "handled"


async def test_middleware_blocks_strangers_deactivated_and_unregistered(session_factory, make_user):
    gone = await make_user("Gone", is_active=False)
    newcomer = await make_user("New", registered=False)
    for telegram_id in (123456, gone.telegram_id, newcomer.telegram_id):
        handler, result = await run_middleware(
            session_factory, tg_message(telegram_id, "/menu", chat_type="group")
        )
        handler.assert_not_awaited()
        assert result is None


async def test_middleware_lets_start_through_for_registration(session_factory):
    handler, _ = await run_middleware(session_factory, tg_message(123456, "/start sometoken"))
    handler.assert_awaited_once()


# --- debt card: what each person sees -----------------------------------------


def callbacks(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row]


async def card(session_factory, viewer, debt):
    async with session_factory() as session:
        return await debt_card(session, viewer, debt)


async def test_pending_card_buttons_depend_on_role(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob, "100000", description="telefon uchun")
    creator_text, creator_kb = await card(session_factory, alice, debt)
    other_text, other_kb = await card(session_factory, bob, debt)
    assert f"d:cancel:{debt.id}" in callbacks(creator_kb)
    assert f"d:ok:{debt.id}" not in callbacks(creator_kb)  # cannot confirm own request
    assert {f"d:ok:{debt.id}", f"d:no:{debt.id}", f"d:counter:{debt.id}"} <= set(callbacks(other_kb))
    assert "100 000 so'm" in other_text and "telefon uchun" in other_text


async def test_card_uses_the_viewers_own_names(session_factory, alice, bob):
    await pick(session_factory, alice, bob, alias="Shahriyor")
    debt = await pending_debt(session_factory, alice, bob)
    alice_text, _ = await card(session_factory, alice, debt)
    bob_text, _ = await card(session_factory, bob, debt)
    assert "Qarz olgan: Shahriyor" in alice_text
    assert "Shahriyor" not in bob_text  # Bob never sees how Alice saved him
    assert "Qarz bergan: Alice" in bob_text


async def test_active_card_buttons(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "500")
    payment = await tx(session_factory, create_payment, bob, debt.id, "100")
    _, creditor_kb = await card(session_factory, alice, debt)
    _, debtor_kb = await card(session_factory, bob, debt)
    assert f"pay:ok:{payment.id}" in callbacks(creditor_kb)  # Alice confirms Bob's payment
    assert f"pay:ok:{payment.id}" not in callbacks(debtor_kb)
    assert f"f:ask:{debt.id}" in callbacks(creditor_kb) and f"f:ask:{debt.id}" not in callbacks(debtor_kb)
    assert f"r:send:{debt.id}" in callbacks(creditor_kb) and f"r:send:{debt.id}" not in callbacks(debtor_kb)


async def test_correction_buttons_only_for_the_other_party(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "500")
    proposal = await tx(session_factory, propose_correction, bob, debt.id, "450")
    alice_text, alice_kb = await card(session_factory, alice, debt)
    _, bob_kb = await card(session_factory, bob, debt)
    assert f"c:ok:{proposal.id}" in callbacks(alice_kb)
    assert f"c:ok:{proposal.id}" not in callbacks(bob_kb)
    assert "450 so'm" in alice_text


async def test_disputed_card(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob, "500")
    disputed = await tx(session_factory, propose_amount, bob, debt.id, "400")
    text, creator_kb = await card(session_factory, alice, disputed)
    assert {f"p:ok:{debt.id}", f"p:no:{debt.id}"} <= set(callbacks(creator_kb))
    assert "400 so'm" in text
