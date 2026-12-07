from decimal import Decimal

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from qarzbot.models import Debt, Payment, User
from qarzbot.services import (
    DomainError,
    consume_invitation,
    create_debt,
    create_payment,
    decide_debt,
    decide_payment,
    decide_proposal,
    enqueue_notification,
    outstanding_balance,
    propose_amount,
    parse_amount,
    register_invitation,
)

router = Router()
MAIN_MENU = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="Add debt", callback_data="menu:add")],
        [
            InlineKeyboardButton(text="Money owed to me", callback_data="menu:owed"),
            InlineKeyboardButton(text="Money I owe", callback_data="menu:owe"),
        ],
        [InlineKeyboardButton(text="My debts", callback_data="menu:debts")],
        [
            InlineKeyboardButton(text="Request repayment", callback_data="menu:remind"),
            InlineKeyboardButton(text="Payment history", callback_data="menu:history"),
        ],
        [
            InlineKeyboardButton(text="Notifications settings", callback_data="menu:notifications"),
            InlineKeyboardButton(text="Account settings", callback_data="menu:account"),
        ],
    ]
)


class DebtForm(StatesGroup):
    direction = State()
    other_user = State()
    amount = State()
    currency = State()
    description = State()
    proposal_amount = State()


class ReminderForm(StatesGroup):
    debt_id = State()


async def registered_user(session_factory: async_sessionmaker[AsyncSession], telegram_id: int) -> User | None:
    async with session_factory() as session:
        return await session.scalar(
            select(User).where(User.telegram_id == telegram_id, User.is_active.is_(True))
        )


async def require_private(message: Message) -> bool:
    if message.chat.type != "private":
        await message.answer("Please use the bot in a private chat.")
        return False
    return True


async def send_debt_notification(
    session: AsyncSession,
    debt: Debt,
    recipient_id: int,
    text: str,
    suffix: str,
    keyboard_type: str | None = None,
) -> None:
    await enqueue_notification(
        session, recipient_id, text, f"debt:{debt.id}:{suffix}", debt.id, keyboard_type
    )


@router.message(CommandStart())
async def start(message: Message, state: FSMContext, session_factory: async_sessionmaker[AsyncSession]) -> None:
    if not await require_private(message):
        return
    await state.clear()
    token = (message.text or "").partition(" ")[2].strip()
    async with session_factory() as session, session.begin():
        user = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        if user is not None and user.is_active:
            await message.answer("Welcome back. Use the menu to manage your debts.", reply_markup=MAIN_MENU)
            return
        if not token:
            await message.answer("This is a private bot. Ask the owner for an invitation link.")
            return
        try:
            user = await consume_invitation(
                session, message.from_user.id, message.from_user.first_name, token
            )
        except DomainError as error:
            await message.answer(str(error))
            return
    await message.answer("Your invitation is accepted. Welcome!", reply_markup=MAIN_MENU)


@router.message(Command("invite"))
async def invite(
    message: Message,
    session_factory: async_sessionmaker[AsyncSession],
    bot: Bot,
    owner_telegram_id: int,
) -> None:
    if not await require_private(message):
        return
    async with session_factory() as session, session.begin():
        actor = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        if actor is None or not actor.is_active:
            await message.answer("You are not registered.")
            return
        bot_info = await bot.get_me()
        if actor.telegram_id != owner_telegram_id:
            await message.answer("Only the bot owner can create invitations.")
            return
        token = await register_invitation(session, actor)
    await message.answer(f"Invitation link (valid for 48 hours):\nhttps://t.me/{bot_info.username}?start={token}")


@router.message(Command("menu"))
async def menu(message: Message) -> None:
    if await require_private(message):
        await message.answer("Choose an action:", reply_markup=MAIN_MENU)


@router.callback_query(F.data == "menu:add")
async def add_debt_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(DebtForm.direction)
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(text="I lent money", callback_data="debt:lend"),
            InlineKeyboardButton(text="I borrowed money", callback_data="debt:borrow"),
        ]]
    )
    await callback.message.answer("Which side of the debt are you recording?", reply_markup=keyboard)
    await callback.answer()


@router.callback_query(F.data.in_({"debt:lend", "debt:borrow"}), DebtForm.direction)
async def add_debt_direction(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(actor_is_creditor=callback.data == "debt:lend")
    await state.set_state(DebtForm.other_user)
    await callback.message.answer("Enter the other registered user's Telegram numeric ID.")
    await callback.answer()


@router.message(DebtForm.other_user)
async def add_debt_other(message: Message, state: FSMContext) -> None:
    if not (message.text or "").isdecimal():
        await message.answer("Enter a numeric Telegram user ID.")
        return
    await state.update_data(other_telegram_id=int(message.text))
    await state.set_state(DebtForm.amount)
    await message.answer("Enter the debt amount (up to two decimal places).")


@router.message(DebtForm.amount)
async def add_debt_amount(message: Message, state: FSMContext) -> None:
    try:
        amount = Decimal((message.text or "").strip())
        if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -2:
            raise ValueError
    except Exception:
        await message.answer("Enter a positive amount with no more than two decimal places.")
        return
    await state.update_data(amount=str(amount))
    await state.set_state(DebtForm.currency)
    await message.answer("Enter the three-letter currency code, for example UZS.")


@router.message(DebtForm.currency)
async def add_debt_currency(message: Message, state: FSMContext) -> None:
    currency = (message.text or "").strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        await message.answer("Enter a three-letter currency code.")
        return
    await state.update_data(currency=currency)
    await state.set_state(DebtForm.description)
    await message.answer("Enter a short reason or description (or send - to skip).")


@router.message(DebtForm.description)
async def add_debt_description(
    message: Message, state: FSMContext, session_factory: async_sessionmaker[AsyncSession], bot
) -> None:
    data = await state.get_data()
    description = "" if (message.text or "").strip() == "-" else (message.text or "").strip()
    if len(description) > 500:
        await message.answer("Description must be at most 500 characters.")
        return
    try:
        async with session_factory() as session, session.begin():
            actor = await session.scalar(
                select(User).where(User.telegram_id == message.from_user.id, User.is_active.is_(True))
            )
            if actor is None:
                await message.answer("You are not registered.")
                await state.clear()
                return
            debt = await create_debt(
                session,
                actor,
                data["other_telegram_id"],
                Decimal(data["amount"]),
                data["currency"],
                description,
                data["actor_is_creditor"],
            )
            recipient_id = debt.debtor_id if debt.created_by_id == debt.creditor_id else debt.creditor_id
            await send_debt_notification(
                session,
                debt,
                recipient_id,
                f"Debt request #{debt.id}: {actor.first_name} recorded "
                f"{debt.amount} {debt.currency}. Review it in your bot.",
                "request",
                "debt",
            )
    except DomainError as error:
        await message.answer(str(error))
        await state.clear()
        return
    await state.clear()
    await message.answer(f"Debt request #{debt.id} was sent for confirmation.", reply_markup=MAIN_MENU)


@router.callback_query(F.data.startswith("debt:confirm:"))
async def confirm_debt(callback: CallbackQuery, session_factory: async_sessionmaker[AsyncSession]) -> None:
    debt_id = int(callback.data.rsplit(":", 1)[1])
    await decide_and_notify(callback, session_factory, debt_id, "confirm")


@router.callback_query(F.data.startswith("debt:reject:"))
async def reject_debt(callback: CallbackQuery, session_factory: async_sessionmaker[AsyncSession]) -> None:
    debt_id = int(callback.data.rsplit(":", 1)[1])
    await decide_and_notify(callback, session_factory, debt_id, "reject")


async def decide_and_notify(callback: CallbackQuery, session_factory, debt_id: int, action: str) -> None:
    try:
        async with session_factory() as session, session.begin():
            actor = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
            if actor is None:
                raise DomainError("You are not registered.")
            debt = await decide_debt(session, actor, debt_id, action)
            await send_debt_notification(
                session,
                debt,
                debt.created_by_id,
                f"Debt request #{debt.id} was {debt.status.lower()} by the other party.",
                f"decision:{debt.status.lower()}",
            )
        await callback.message.answer(f"Debt request #{debt_id} {action}ed.")
    except DomainError as error:
        await callback.answer(str(error), show_alert=True)
        return
    await callback.answer()


@router.callback_query(F.data.startswith("debt:propose:"))
async def propose_debt_amount(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(proposal_debt_id=int(callback.data.rsplit(":", 1)[1]))
    await state.set_state(DebtForm.proposal_amount)
    await callback.message.answer("Enter your proposed amount.")
    await callback.answer()


@router.message(DebtForm.proposal_amount)
async def submit_proposal(
    message: Message, state: FSMContext, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    data = await state.get_data()
    try:
        amount = parse_amount((message.text or "").strip())
        async with session_factory() as session, session.begin():
            actor = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
            if actor is None:
                raise DomainError("You are not registered.")
            debt = await propose_amount(session, actor, data["proposal_debt_id"], amount)
            requester = await session.get(User, debt.created_by_id)
            await send_debt_notification(
                session,
                debt,
                debt.created_by_id,
                f"A counterproposal of {debt.proposed_amount} {debt.currency} was made for debt #{debt.id}.",
                "counterproposal",
                "proposal",
            )
    except DomainError as error:
        await message.answer(str(error))
        await state.clear()
        return
    await state.clear()
    await message.answer(f"Counterproposal sent to {requester.first_name if requester else 'the requester'}.")


@router.callback_query(F.data.startswith("proposal:accept:"))
async def accept_proposal(callback: CallbackQuery, session_factory: async_sessionmaker[AsyncSession]) -> None:
    await decide_proposal_callback(callback, session_factory, True)


@router.callback_query(F.data.startswith("proposal:reject:"))
async def reject_proposal(callback: CallbackQuery, session_factory: async_sessionmaker[AsyncSession]) -> None:
    await decide_proposal_callback(callback, session_factory, False)


async def decide_proposal_callback(callback: CallbackQuery, session_factory, accept: bool) -> None:
    debt_id = int(callback.data.rsplit(":", 1)[1])
    try:
        async with session_factory() as session, session.begin():
            actor = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
            if actor is None:
                raise DomainError("You are not registered.")
            debt = await decide_proposal(session, actor, debt_id, accept)
            await send_debt_notification(
                session, debt,                 debt.debtor_id if debt.created_by_id == debt.creditor_id else debt.creditor_id,
                f"Counterproposal for debt #{debt.id} was {'accepted' if accept else 'rejected'}.",
                f"proposal:{'accepted' if accept else 'rejected'}",
            )
    except DomainError as error:
        await callback.answer(str(error), show_alert=True)
        return
    await callback.message.answer("Counterproposal decision recorded.")
    await callback.answer()


@router.callback_query(F.data.startswith("payment:confirm:"))
async def confirm_payment(callback: CallbackQuery, session_factory: async_sessionmaker[AsyncSession]) -> None:
    await decide_payment_callback(callback, session_factory, True)


@router.callback_query(F.data.startswith("payment:reject:"))
async def reject_payment(callback: CallbackQuery, session_factory: async_sessionmaker[AsyncSession]) -> None:
    await decide_payment_callback(callback, session_factory, False)


async def decide_payment_callback(callback: CallbackQuery, session_factory, confirm: bool) -> None:
    payment_id = int(callback.data.rsplit(":", 1)[1])
    try:
        async with session_factory() as session, session.begin():
            actor = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
            if actor is None:
                raise DomainError("You are not registered.")
            payment = await decide_payment(session, actor, payment_id, confirm)
            await enqueue_notification(
                session,
                payment.payer_id if actor.id == payment.receiver_id else payment.receiver_id,
                f"Payment #{payment.id} was {'confirmed' if confirm else 'rejected'}.",
                f"payment:{payment.id}:{payment.status.lower()}",
                payment.debt_id,
            )
    except DomainError as error:
        await callback.answer(str(error), show_alert=True)
        return
    await callback.message.answer(f"Payment #{payment_id} decision recorded.")
    await callback.answer()


@router.callback_query(F.data == "menu:debts")
@router.callback_query(F.data == "menu:owed")
@router.callback_query(F.data == "menu:owe")
async def list_debts(callback: CallbackQuery, session_factory: async_sessionmaker[AsyncSession]) -> None:
    async with session_factory() as session:
        actor = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        if actor is None:
            await callback.answer("You are not registered.", show_alert=True)
            return
        query = select(Debt).where(
            Debt.status.in_(("PENDING", "ACTIVE", "DISPUTED", "REJECTED", "COMPLETED")),
            (Debt.creditor_id == actor.id) | (Debt.debtor_id == actor.id),
        ).order_by(Debt.created_at.desc()).limit(20)
        if callback.data == "menu:owed":
            query = query.where(Debt.creditor_id == actor.id, Debt.status == "ACTIVE")
        elif callback.data == "menu:owe":
            query = query.where(Debt.debtor_id == actor.id, Debt.status == "ACTIVE")
        debts = list(await session.scalars(query))
        lines = []
        for debt in debts:
            other_id = debt.debtor_id if actor.id == debt.creditor_id else debt.creditor_id
            other = await session.get(User, other_id)
            balance = await outstanding_balance(session, debt) if debt.status in ("ACTIVE", "COMPLETED") else debt.amount
            lines.append(f"#{debt.id} {balance} {debt.currency} — {other.first_name if other else 'member'} [{debt.status}]")
        await callback.message.answer("\n".join(lines) if lines else "No debts to show.", reply_markup=MAIN_MENU)
    await callback.answer()


@router.callback_query(F.data == "menu:remind")
async def manual_reminder_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(ReminderForm.debt_id)
    await callback.message.answer("Enter the ID of an active debt where you are the creditor.")
    await callback.answer()


@router.message(ReminderForm.debt_id)
async def send_manual_reminder(message: Message, state: FSMContext, session_factory) -> None:
    if not (message.text or "").isdecimal():
        await message.answer("Enter a debt ID.")
        return
    try:
        async with session_factory() as session, session.begin():
            actor = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
            debt = await session.get(Debt, int(message.text))
            if actor is None or debt is None or debt.creditor_id != actor.id or debt.status != "ACTIVE":
                raise DomainError("You can remind only a debtor on your active debt.")
            debtor = await session.get(User, debt.debtor_id)
            balance = await outstanding_balance(session, debt)
            await enqueue_notification(
                session,
                debtor.id,
                f"Hello! {actor.first_name} is requesting repayment of your outstanding debt of "
                f"{balance} {debt.currency}.",
                f"manual-reminder:{debt.id}:{message.message_id}",
                debt.id,
            )
    except DomainError as error:
        await message.answer(str(error))
        return
    await state.clear()
    await message.answer("Your repayment reminder has been queued.")


@router.callback_query(F.data == "menu:history")
async def payment_history(callback: CallbackQuery, session_factory) -> None:
    async with session_factory() as session:
        actor = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        if actor is None:
            await callback.answer("You are not registered.", show_alert=True)
            return
        payments = list(
            await session.scalars(
                select(Payment)
                .where((Payment.payer_id == actor.id) | (Payment.receiver_id == actor.id))
                .order_by(Payment.created_at.desc())
                .limit(20)
            )
        )
        text = "\n".join(
            f"Payment #{p.id} for debt #{p.debt_id}: {p.amount} {p.currency} [{p.status}]"
            for p in payments
        )
        await callback.message.answer(text or "No payment history.", reply_markup=MAIN_MENU)
    await callback.answer()


@router.callback_query(F.data == "menu:notifications")
async def notification_settings(callback: CallbackQuery) -> None:
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(text="Enable", callback_data="notifications:on"),
            InlineKeyboardButton(text="Disable", callback_data="notifications:off"),
        ]]
    )
    await callback.message.answer("Choose automatic reminder setting:", reply_markup=keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("notifications:"))
async def set_notifications(callback: CallbackQuery, session_factory) -> None:
    enabled = callback.data.endswith(":on")
    async with session_factory() as session, session.begin():
        user = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        if user is None:
            await callback.answer("You are not registered.", show_alert=True)
            return
        user.reminders_enabled = enabled
    await callback.message.answer(f"Automatic reminders {'enabled' if enabled else 'disabled'}.")
    await callback.answer()


@router.callback_query(F.data == "menu:account")
async def account(callback: CallbackQuery) -> None:
    await callback.message.answer(f"Telegram account ID: {callback.from_user.id}\nUse /menu to return.")
    await callback.answer()


@router.message(Command("pay"))
async def pay_command(message: Message, session_factory) -> None:
    parts = (message.text or "").split()
    if len(parts) != 3 or not parts[1].isdecimal():
        await message.answer("Usage: /pay <debt_id> <amount>")
        return
    try:
        async with session_factory() as session, session.begin():
            actor = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
            if actor is None:
                raise DomainError("You are not registered.")
            payment = await create_payment(session, actor, int(parts[1]), Decimal(parts[2]))
            receiver = await session.get(User, payment.receiver_id)
            await enqueue_notification(
                session,
                payment.receiver_id if actor.id == payment.payer_id else payment.payer_id,
                f"Payment proposal #{payment.id}: {payment.amount} {payment.currency} for debt #{payment.debt_id}. "
                "Confirm or reject it in the bot.",
                f"payment:{payment.id}:proposal",
                payment.debt_id,
                "payment",
                "payment",
            )
    except (DomainError, ArithmeticError) as error:
        await message.answer(str(error))
        return
    await message.answer(f"Payment proposal #{payment.id} was sent to {receiver.first_name}.")


@router.message(Command("debts"))
async def debts_command(message: Message, session_factory) -> None:
    if await require_private(message):
        await message.answer("Use the menu to view your debts.", reply_markup=MAIN_MENU)


@router.message(Command("notifications"))
async def notifications_command(message: Message, session_factory) -> None:
    parts = (message.text or "").split()
    if len(parts) != 2 or parts[1].lower() not in {"on", "off"}:
        await message.answer("Usage: /notifications on|off")
        return
    async with session_factory() as session, session.begin():
        user = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        if user is None:
            await message.answer("You are not registered.")
            return
        user.reminders_enabled = parts[1].lower() == "on"
    await message.answer(f"Automatic reminders {'enabled' if user.reminders_enabled else 'disabled'}.")


@router.message()
async def help_message(message: Message) -> None:
    if await require_private(message):
        await message.answer("Use /menu to open the bot menu.")
