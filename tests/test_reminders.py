from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select

from qarzbot.models import Debt, Notification, User
from qarzbot.reminders import deliver_pending_notifications
from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import SendMessage

from qarzbot.services import (
    DomainError,
    REMINDER_INTERVALS,
    request_repayment,
    add_calendar_interval,
    create_payment,
    decide_payment,
    schedule_due_reminders,
)

from helpers import active_debt, tx

NOW = datetime(2026, 1, 31, 9, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("interval", "expected"),
    [
        ("2d", datetime(2026, 2, 2, 9, 0, tzinfo=timezone.utc)),
        ("3d", datetime(2026, 2, 3, 9, 0, tzinfo=timezone.utc)),
        ("4d", datetime(2026, 2, 4, 9, 0, tzinfo=timezone.utc)),
        ("1w", datetime(2026, 2, 7, 9, 0, tzinfo=timezone.utc)),
        ("2w", datetime(2026, 2, 14, 9, 0, tzinfo=timezone.utc)),
        ("1m", datetime(2026, 2, 28, 9, 0, tzinfo=timezone.utc)),  # clamps to month end
        ("2m", datetime(2026, 3, 31, 9, 0, tzinfo=timezone.utc)),
    ],
)
def test_calendar_intervals(interval, expected):
    assert add_calendar_interval(NOW, interval) == expected


def test_month_interval_crosses_year():
    assert add_calendar_interval(datetime(2026, 12, 15, tzinfo=timezone.utc), "1m").year == 2027


def test_unknown_interval():
    with pytest.raises(ValueError):
        add_calendar_interval(NOW, "5y")


async def make_due(session_factory, debt):
    async with session_factory() as session, session.begin():
        stored = await session.get(Debt, debt.id)
        stored.next_reminder_at = NOW - timedelta(minutes=1)


async def notification_count(session_factory):
    async with session_factory() as session:
        return await session.scalar(select(func.count(Notification.id)))


async def test_due_debt_gets_one_reminder_and_a_new_random_date(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob)
    await make_due(session_factory, debt)
    assert await tx(session_factory, schedule_due_reminders, NOW) == 1
    assert await tx(session_factory, schedule_due_reminders, NOW) == 0  # no duplicate
    assert await notification_count(session_factory) == 1
    async with session_factory() as session:
        stored = await session.get(Debt, debt.id)
        allowed = {add_calendar_interval(NOW, i) for i in REMINDER_INTERVALS}
        assert stored.next_reminder_at in allowed
        notification = await session.scalar(select(Notification))
        assert notification.recipient_id == bob.id


async def test_partial_payment_keeps_reminders(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "100")
    payment = await tx(session_factory, create_payment, bob, debt.id, "40")
    await tx(session_factory, decide_payment, alice, payment.id, True)
    await make_due(session_factory, debt)
    assert await tx(session_factory, schedule_due_reminders, NOW) == 1
    async with session_factory() as session:
        notification = await session.scalar(select(Notification))
        assert "60 so'm" in notification.text


async def test_completed_debt_gets_no_reminder(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "100")
    payment = await tx(session_factory, create_payment, bob, debt.id, "100")
    await tx(session_factory, decide_payment, alice, payment.id, True)
    assert await tx(session_factory, schedule_due_reminders, NOW + timedelta(days=400)) == 0
    assert await notification_count(session_factory) == 0


async def test_paused_debtor_gets_no_reminder(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob)
    async with session_factory() as session, session.begin():
        (await session.get(User, bob.id)).reminders_enabled = False
    await make_due(session_factory, debt)
    assert await tx(session_factory, schedule_due_reminders, NOW) == 0
    assert await notification_count(session_factory) == 0


async def test_reminder_state_survives_restart(session_factory, alice, bob):
    """Due dates live in the database, so a fresh worker picks them up."""
    debt = await active_debt(session_factory, alice, bob)
    await make_due(session_factory, debt)
    # nothing in memory: a brand-new call finds the due debt
    assert await tx(session_factory, schedule_due_reminders, NOW) == 1


async def test_delivery_success_and_retry_on_failure(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob)
    await make_due(session_factory, debt)
    await tx(session_factory, schedule_due_reminders, NOW)

    failing_bot = SimpleNamespace(send_message=AsyncMock(side_effect=RuntimeError("network down")))
    await deliver_pending_notifications(failing_bot, session_factory)
    async with session_factory() as session:
        notification = await session.scalar(select(Notification))
        assert notification.status == "PENDING"
        assert notification.attempts == 1
        assert notification.next_attempt_at > datetime.now(timezone.utc)
        notification_id = notification.id

    async with session_factory() as session, session.begin():
        (await session.get(Notification, notification_id)).next_attempt_at = NOW
    ok_bot = SimpleNamespace(send_message=AsyncMock())
    await deliver_pending_notifications(ok_bot, session_factory)
    ok_bot.send_message.assert_awaited_once()
    assert ok_bot.send_message.await_args.args[0] == bob.telegram_id
    async with session_factory() as session:
        assert (await session.get(Notification, notification_id)).status == "SENT"


async def test_blocked_recipient_is_not_retried(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob)
    await make_due(session_factory, debt)
    await tx(session_factory, schedule_due_reminders, NOW)
    blocked = TelegramForbiddenError(
        method=SendMessage(chat_id=bob.telegram_id, text="x"), message="Forbidden: bot was blocked by the user"
    )
    bot = SimpleNamespace(send_message=AsyncMock(side_effect=blocked))
    await deliver_pending_notifications(bot, session_factory)
    async with session_factory() as session:
        notification = await session.scalar(select(Notification))
        assert notification.status == "FAILED"
        assert "blocked" in notification.last_error


async def test_reminder_buttons_open_the_debt(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob)
    await make_due(session_factory, debt)
    await tx(session_factory, schedule_due_reminders, NOW)
    bot = SimpleNamespace(send_message=AsyncMock())
    await deliver_pending_notifications(bot, session_factory)
    markup = bot.send_message.await_args.kwargs["reply_markup"]
    assert markup.inline_keyboard[0][0].callback_data == f"d:open:{debt.id}"


async def test_manual_reminder_once_per_day_and_only_by_creditor(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob)
    with pytest.raises(DomainError):
        await tx(session_factory, request_repayment, bob, debt.id, NOW.date())
    await tx(session_factory, request_repayment, alice, debt.id, NOW.date())
    with pytest.raises(DomainError):
        await tx(session_factory, request_repayment, alice, debt.id, NOW.date())
    await tx(session_factory, request_repayment, alice, debt.id, (NOW + timedelta(days=1)).date())
    assert await notification_count(session_factory) == 2


async def test_unregistered_debtor_is_never_messaged(session_factory, alice, make_user):
    """Reminders only go to members; a placeholder cannot even have an active debt."""
    newcomer = await make_user("New", registered=False)
    from helpers import pending_debt

    await pending_debt(session_factory, alice, newcomer, "100")
    assert await tx(session_factory, schedule_due_reminders, NOW + timedelta(days=400)) == 0


async def test_wakeup_delivers_without_waiting_for_the_poll(session_factory, alice, bob):
    """Messages must go out right after an action, not at the next 30-60 s poll."""
    import asyncio

    from qarzbot.reminders import DeliveryWakeup, reminder_loop
    from qarzbot.services import notify

    bot = SimpleNamespace(send_message=AsyncMock())
    wakeup = DeliveryWakeup()
    worker = asyncio.create_task(reminder_loop(bot, session_factory, 3600, wakeup))
    try:
        await asyncio.sleep(0.2)  # first round: nothing to send
        await tx(session_factory, notify, bob.id, "salom", "k-wake")
        wakeup.wake()
        for _ in range(50):
            if bot.send_message.await_count:
                break
            await asyncio.sleep(0.05)
        bot.send_message.assert_awaited_once()  # well under the 3600 s poll interval
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


async def test_wakeup_times_out_quietly():
    from qarzbot.reminders import DeliveryWakeup

    assert await DeliveryWakeup().wait(0.01) is False
