"""Telegram handlers: collect input, call services, show results.

No financial rule lives here. Every action re-loads the member from the
database and the service re-checks that this member may do it, so a forged or
replayed button press cannot act on someone else's debt.
"""

from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
import functools
from typing import Any

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, ReplyKeyboardRemove
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from qarzbot import keyboards as kb
from qarzbot.middlewares import NOT_A_MEMBER_TEXT
from qarzbot.models import Debt, DebtProposal, User
from qarzbot.services import (
    DomainError,
    awaiting_my_answer,
    balance_summary,
    cancel_debt,
    clean_reason,
    consume_invitation,
    contact_user,
    create_debt,
    create_payment,
    debt_for_party,
    decide_correction,
    decide_debt,
    decide_payment,
    decide_proposal,
    display_name,
    forgive_debt,
    format_money,
    list_debts,
    notify,
    other_party_id,
    parse_amount,
    parse_currency,
    propose_amount,
    propose_correction,
    recent_contacts,
    register_by_debt,
    register_invitation,
    remember_contact,
    rename_contact,
    request_repayment,
    require_member,
)
from qarzbot.views import balance_text, debt_card, debt_line

router = Router()
router.message.filter(F.chat.type == "private")

SessionFactory = async_sessionmaker[AsyncSession]
START_PARAMETER = "debt"  # t.me/<bot>?start=debt — joining through a debt; no secret needed


class NewDebt(StatesGroup):
    direction = State()
    person = State()
    alias = State()
    amount = State()
    currency = State()
    description = State()
    confirm = State()


class Input(StatesGroup):
    """Free-text answers for an action on one record: {"kind": ..., "id": ...}."""

    reason = State()
    amount = State()


# --------------------------------------------------------------------------- helpers


async def load_member(session: AsyncSession, telegram_id: int) -> User:
    return require_member(await session.scalar(select(User).where(User.telegram_id == telegram_id)))


def callback_entity_id(callback: CallbackQuery) -> int:
    """Parse the trailing numeric ID of callback data; never trust its format."""
    raw_id = (callback.data or "").rsplit(":", 1)[-1]
    if not raw_id.isdecimal() or len(raw_id) > 18:
        raise DomainError("Noto'g'ri so'rov.")
    return int(raw_id)


def callback_errors(handler: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
    """Show business-rule errors as an alert instead of failing silently."""

    @functools.wraps(handler)
    async def wrapper(callback: CallbackQuery, *args: Any, **kwargs: Any) -> Any:
        try:
            return await handler(callback, *args, **kwargs)
        except DomainError as error:
            await callback.answer(str(error), show_alert=True)

    return wrapper


async def show(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    """Replace the message the button was on; send a new one if that is not possible."""
    await callback.answer()
    if callback.message is not None:
        try:
            await callback.message.edit_text(text, reply_markup=markup)
            return
        except TelegramBadRequest:
            pass
        await callback.message.answer(text, reply_markup=markup)


async def name_for(session: AsyncSession, recipient_id: int, user_id: int) -> str:
    """How `recipient` knows `user` (their own alias, else the Telegram name)."""
    recipient = await session.get(User, recipient_id)
    return await display_name(session, recipient, user_id) if recipient else "A'zo"


async def card_for(session: AsyncSession, actor: User, debt_id: int) -> tuple[str, InlineKeyboardMarkup]:
    return await debt_card(session, actor, await debt_for_party(session, actor, debt_id))


# --------------------------------------------------------------------------- start / menu


@router.message(CommandStart())
async def start(message: Message, command: CommandObject, state: FSMContext, session_factory: SessionFactory) -> None:
    await state.clear()
    token = (command.args or "").strip()
    tg_user = message.from_user
    async with session_factory() as session, session.begin():
        user = await session.scalar(select(User).where(User.telegram_id == tg_user.id))
        joined = False
        if user is None or not user.is_member:
            try:
                if token and token != START_PARAMETER:
                    user = await consume_invitation(session, tg_user.id, tg_user.first_name, token)
                else:
                    user = await register_by_debt(session, tg_user.id, tg_user.first_name)
            except DomainError as error:
                await message.answer(str(error))
                return
            if user is None:
                await message.answer(NOT_A_MEMBER_TEXT)
                return
            joined = True
        waiting = await awaiting_my_answer(session, user)
        cards = [await debt_card(session, user, debt) for debt in waiting[:5]]
    greeting = "Xush kelibsiz! 👋" if joined else "Qaytganingiz bilan! 👋"
    if cards:
        greeting += f"\nSizning javobingizni {len(waiting)} ta so'rov kutmoqda 👇"
    await message.answer(greeting, reply_markup=kb.MAIN_MENU)
    for text, markup in cards:
        await message.answer(text, reply_markup=markup)


@router.message(Command("menu"))
async def menu_command(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("🏠 Asosiy menyu", reply_markup=kb.MAIN_MENU)


@router.callback_query(F.data == "m:home")
async def menu_home(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await show(callback, "🏠 Asosiy menyu", kb.MAIN_MENU)


@router.message(Command("invite"))
async def invite(message: Message, session_factory: SessionFactory, bot: Bot, owner_telegram_id: int) -> None:
    if message.from_user.id != owner_telegram_id:
        await message.answer("Taklif havolasini faqat bot egasi yarata oladi.")
        return
    async with session_factory() as session, session.begin():
        token = await register_invitation(session, await load_member(session, message.from_user.id))
    me = await bot.me()
    await message.answer(
        "Bir martalik taklif havolasi (48 soat amal qiladi):\n"
        f"https://t.me/{me.username}?start={token}"
    )


@router.message(Command("help"))
async def help_command(message: Message) -> None:
    await message.answer(
        "Qarz faqat ikkala tomon tasdiqlagandan keyin kuchga kiradi.\n\n"
        "➕ Qarz qo'shish — odamni Telegram kontaktlaringizdan tanlaysiz, summa va izoh yozasiz.\n"
        "Ikkinchi tomon tasdiqlaydi, rad etadi (sababi bilan) yoki boshqa summa taklif qiladi.\n"
        "To'lovni istalgan tomon yozadi, ikkinchisi tasdiqlaydi.\n\n"
        "/menu — menyu",
        reply_markup=kb.MAIN_MENU,
    )


# --------------------------------------------------------------------------- new debt


@router.callback_query(F.data == "m:add")
async def new_debt_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(NewDebt.direction)
    await show(callback, "Qaysi tomondasiz?", kb.DIRECTION)


@router.callback_query(F.data == "n:abort")
@router.message(F.text == kb.CANCEL_TEXT)
async def new_debt_abort(event: CallbackQuery | Message, state: FSMContext) -> None:
    await state.clear()
    message = event.message if isinstance(event, CallbackQuery) else event
    if isinstance(event, CallbackQuery):
        await event.answer()
    await message.answer("Bekor qilindi.", reply_markup=ReplyKeyboardRemove())
    await message.answer("🏠 Asosiy menyu", reply_markup=kb.MAIN_MENU)


@router.callback_query(NewDebt.direction, F.data.in_({"n:dir:lend", "n:dir:borrow"}))
async def new_debt_direction(callback: CallbackQuery, state: FSMContext, session_factory: SessionFactory) -> None:
    lend = callback.data == "n:dir:lend"
    await state.update_data(lend=lend)
    await state.set_state(NewDebt.person)
    async with session_factory() as session:
        actor = await load_member(session, callback.from_user.id)
        contacts = [(c.user_id, c.alias) for c in await recent_contacts(session, actor)]
    await callback.answer()
    who = "Kimga qarz berdingiz?" if lend else "Kimdan qarz oldingiz?"
    await callback.message.answer(
        f"{who}\nPastdagi «👤 Kontaktlardan tanlash» tugmasini bosing. "
        "Botga faqat shu odamning Telegram ID'si va ismi keladi, telefon raqami emas.",
        reply_markup=kb.pick_person(),
    )
    if contacts:
        await callback.message.answer("Yoki avval tanlaganlaringizdan:", reply_markup=kb.recent_contacts(contacts))


@router.message(NewDebt.person, F.users_shared)
async def new_debt_person_shared(message: Message, state: FSMContext, session_factory: SessionFactory) -> None:
    shared = message.users_shared.users[0]
    first_name = " ".join(filter(None, [shared.first_name, shared.last_name])) or None
    try:
        async with session_factory() as session, session.begin():
            actor = await load_member(session, message.from_user.id)
            person = await remember_contact(session, actor, shared.user_id, first_name)
            alias = await display_name(session, actor, person.id)
    except DomainError as error:
        await message.answer(str(error))
        return
    await state.update_data(other_user_id=person.id, other_name=alias)
    await state.set_state(NewDebt.alias)
    await message.answer(f"Tanlandi: {alias}", reply_markup=ReplyKeyboardRemove())
    await message.answer(
        "Bu odamni qanday nom bilan saqlaymiz? Bu nom faqat sizga ko'rinadi.\nYangi nom yozing yoki tugmani bosing:",
        reply_markup=kb.keep_alias(alias),
    )


@router.callback_query(NewDebt.person, F.data.startswith("n:pick:"))
@callback_errors
async def new_debt_person_recent(callback: CallbackQuery, state: FSMContext, session_factory: SessionFactory) -> None:
    async with session_factory() as session:
        actor = await load_member(session, callback.from_user.id)
        person = await contact_user(session, actor, callback_entity_id(callback))
        alias = await display_name(session, actor, person.id)
    await state.update_data(other_user_id=person.id, other_name=alias)
    await callback.answer()
    await callback.message.answer(f"Tanlandi: {alias}", reply_markup=ReplyKeyboardRemove())
    await ask_amount(callback.message, state)


@router.message(NewDebt.person)
async def new_debt_person_typed(message: Message) -> None:
    await message.answer("Iltimos, pastdagi «👤 Kontaktlardan tanlash» tugmasi orqali tanlang.", reply_markup=kb.pick_person())


@router.message(NewDebt.alias, F.text)
async def new_debt_alias_typed(message: Message, state: FSMContext, session_factory: SessionFactory) -> None:
    data = await state.get_data()
    try:
        async with session_factory() as session, session.begin():
            actor = await load_member(session, message.from_user.id)
            await rename_contact(session, actor, data["other_user_id"], message.text)
            alias = await display_name(session, actor, data["other_user_id"])
    except DomainError as error:
        await message.answer(str(error))
        return
    await state.update_data(other_name=alias)
    await ask_amount(message, state)


@router.callback_query(NewDebt.alias, F.data == "n:alias:keep")
async def new_debt_alias_keep(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await ask_amount(callback.message, state)


async def ask_amount(message: Message, state: FSMContext) -> None:
    await state.set_state(NewDebt.amount)
    await message.answer("Summani yozing. Masalan: 100000 yoki 100 000")


@router.message(NewDebt.amount, F.text)
async def new_debt_amount(message: Message, state: FSMContext) -> None:
    try:
        amount = parse_amount(message.text)
    except DomainError as error:
        await message.answer(str(error))
        return
    await state.update_data(amount=str(amount))
    await state.set_state(NewDebt.currency)
    await message.answer("Valyutani tanlang yoki 3 harfli kodini yozing:", reply_markup=kb.currencies())


async def set_currency(message: Message, state: FSMContext, raw: str) -> None:
    try:
        currency = parse_currency(raw)
    except DomainError as error:
        await message.answer(str(error))
        return
    await state.update_data(currency=currency)
    await state.set_state(NewDebt.description)
    await message.answer(
        "Izoh yozing (ixtiyoriy). Masalan: «telefon uchun», «to'yga».", reply_markup=kb.SKIP_DESCRIPTION
    )


@router.callback_query(NewDebt.currency, F.data.startswith("n:cur:"))
async def new_debt_currency_button(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await set_currency(callback.message, state, callback.data.rsplit(":", 1)[-1])


@router.message(NewDebt.currency, F.text)
async def new_debt_currency_typed(message: Message, state: FSMContext) -> None:
    await set_currency(message, state, message.text)


async def ask_confirmation(message: Message, state: FSMContext, description: str) -> None:
    await state.update_data(description=description)
    await state.set_state(NewDebt.confirm)
    data = await state.get_data()
    amount = format_money(parse_amount(data["amount"]), data["currency"])
    lender, borrower = ("Siz", data["other_name"]) if data["lend"] else (data["other_name"], "Siz")
    lines = [
        "Tekshiring:",
        f"📤 Qarz bergan: {lender}",
        f"📥 Qarz olgan: {borrower}",
        f"💰 Summa: {amount}",
    ]
    if description:
        lines.append(f"📝 Izoh: {description}")
    lines.append("\nIkkinchi tomon tasdiqlamaguncha qarz kuchga kirmaydi.")
    await message.answer("\n".join(lines), reply_markup=kb.CONFIRM_NEW_DEBT)


@router.message(NewDebt.description, F.text)
async def new_debt_description(message: Message, state: FSMContext) -> None:
    description = message.text.strip()
    if len(description) > 500:
        await message.answer("Izoh 500 belgidan oshmasin.")
        return
    await ask_confirmation(message, state, description)


@router.callback_query(NewDebt.description, F.data == "n:desc:skip")
async def new_debt_description_skip(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await ask_confirmation(callback.message, state, "")


@router.callback_query(NewDebt.confirm, F.data == "n:send")
@callback_errors
async def new_debt_send(callback: CallbackQuery, state: FSMContext, session_factory: SessionFactory, bot: Bot) -> None:
    data = await state.get_data()
    await state.clear()  # a second tap now finds no draft
    async with session_factory() as session, session.begin():
        actor = await load_member(session, callback.from_user.id)
        debt = await create_debt(
            session, actor, data["other_user_id"], data["amount"], data["currency"], data["description"], data["lend"]
        )
        other_id = other_party_id(debt, actor.id)
        actor_name = await name_for(session, other_id, actor.id)
        direction = "sizga qarz berganini" if debt.creditor_id == actor.id else "sizdan qarz olganini"
        delivered = await notify(
            session,
            other_id,
            f"📩 {actor_name} {direction} yozdi:\n"
            f"💰 {format_money(debt.amount, debt.currency)}"
            + (f"\n📝 {debt.description}" if debt.description else "")
            + "\n\nTo'g'rimi?",
            f"debt:{debt.id}:request",
            debt.id,
            "debt",
        )
        debt_id = debt.id
        text, markup = await debt_card(session, actor, debt)
    await show(callback, text, markup)
    if delivered:
        await callback.message.answer(f"✅ So'rov #{debt_id} {data['other_name']}ga yuborildi.")
        return
    me = await bot.me()
    link = f"https://t.me/{me.username}?start={START_PARAMETER}"
    await callback.message.answer(
        f"{data['other_name']} hali botdan foydalanmaydi, shuning uchun bot unga o'zi yoza olmaydi.\n"
        "Unga havolani yuboring: botni ochib «Start» bosishi bilan so'rovingizni ko'radi.\n\n"
        f"{link}",
        reply_markup=kb.share_link(link, "Qarz daftarimizdagi yozuvni tasdiqlab qo'ying, iltimos:"),
    )


# --------------------------------------------------------------------------- lists


@router.callback_query(F.data.in_({"m:open", "m:closed"}))
async def debts_list(callback: CallbackQuery, state: FSMContext, session_factory: SessionFactory) -> None:
    await state.clear()
    closed = callback.data == "m:closed"
    async with session_factory() as session:
        actor = await load_member(session, callback.from_user.id)
        debts = await list_debts(session, actor, closed=closed)
        rows = [[kb.button(await debt_line(session, actor, d), f"d:open:{d.id}")] for d in debts]
    title = "📜 Yopilgan qarzlar" if closed else "📒 Ochiq qarzlar"
    if not debts:
        title += "\n\nHozircha yo'q."
    else:
        title += "\n📤 — siz berdingiz, 📥 — siz oldingiz. Batafsil uchun bosing:"
    rows.append([kb.button("🏠 Menyu", "m:home")])
    await show(callback, title, kb.inline(*rows))


@router.callback_query(F.data == "m:balance")
async def balance(callback: CallbackQuery, session_factory: SessionFactory) -> None:
    async with session_factory() as session:
        actor = await load_member(session, callback.from_user.id)
        text = balance_text(await balance_summary(session, actor))
    await show(callback, text, kb.BACK_TO_MENU)


@router.callback_query(F.data == "m:settings")
async def settings(callback: CallbackQuery, session_factory: SessionFactory) -> None:
    async with session_factory() as session:
        actor = await load_member(session, callback.from_user.id)
    state_text = "yoqilgan 🔔" if actor.reminders_enabled else "o'chirilgan 🔕"
    await show(
        callback,
        f"⚙️ Sozlamalar\n\nAvtomatik eslatmalar (siz qarzdor bo'lgan qarzlar bo'yicha): {state_text}",
        kb.settings(actor.reminders_enabled),
    )


@router.callback_query(F.data.in_({"s:rem:on", "s:rem:off"}))
async def settings_reminders(callback: CallbackQuery, session_factory: SessionFactory) -> None:
    enabled = callback.data == "s:rem:on"
    async with session_factory() as session, session.begin():
        actor = await load_member(session, callback.from_user.id)
        actor.reminders_enabled = enabled
    status = "yoqildi 🔔" if enabled else "o'chirildi 🔕"
    await show(callback, f"Avtomatik eslatmalar {status}.", kb.settings(enabled))


# --------------------------------------------------------------------------- debt card


@router.callback_query(F.data.startswith("d:open:"))
@callback_errors
async def debt_open(callback: CallbackQuery, state: FSMContext, session_factory: SessionFactory) -> None:
    if await state.get_state() in (Input.reason.state, Input.amount.state):
        await state.clear()
    async with session_factory() as session:
        actor = await load_member(session, callback.from_user.id)
        text, markup = await card_for(session, actor, callback_entity_id(callback))
    await show(callback, text, markup)


@router.callback_query(F.data.startswith("d:ok:"))
@callback_errors
async def debt_confirm(callback: CallbackQuery, session_factory: SessionFactory) -> None:
    async with session_factory() as session, session.begin():
        actor = await load_member(session, callback.from_user.id)
        debt = await decide_debt(session, actor, callback_entity_id(callback), "confirm")
        name = await name_for(session, debt.created_by_id, actor.id)
        await notify(
            session, debt.created_by_id,
            f"✅ {name} qarzni tasdiqladi: {format_money(debt.amount, debt.currency)}. Endi u kuchda.",
            f"debt:{debt.id}:confirmed", debt.id, "open",
        )
        text, markup = await debt_card(session, actor, debt)
    await show(callback, text, markup)


async def ask_input(callback: CallbackQuery, state: FSMContext, field: State, kind: str, record_id: int,
                    debt_id: int, prompt: str) -> None:
    await state.set_state(field)
    await state.update_data(kind=kind, id=record_id, debt_id=debt_id)
    await callback.answer()
    await callback.message.answer(prompt, reply_markup=kb.inline([kb.button("↩️ Ortga", f"d:open:{debt_id}")]))


@router.callback_query(F.data.startswith("d:no:"))
@callback_errors
async def debt_reject_ask(callback: CallbackQuery, state: FSMContext, session_factory: SessionFactory) -> None:
    debt_id = callback_entity_id(callback)
    async with session_factory() as session:
        actor = await load_member(session, callback.from_user.id)
        debt = await debt_for_party(session, actor, debt_id)
        if debt.status != "PENDING" or debt.created_by_id == actor.id:
            raise DomainError("Bu so'rovni endi rad etib bo'lmaydi.")
    await ask_input(callback, state, Input.reason, "reject_debt", debt_id, debt_id,
                    "Nega rad etyapsiz? Sababini yozing (majburiy):")


@router.callback_query(F.data.startswith("d:counter:"))
@callback_errors
async def debt_counter_ask(callback: CallbackQuery, state: FSMContext, session_factory: SessionFactory) -> None:
    debt_id = callback_entity_id(callback)
    async with session_factory() as session:
        actor = await load_member(session, callback.from_user.id)
        debt = await debt_for_party(session, actor, debt_id)
        if debt.status != "PENDING" or debt.created_by_id == actor.id:
            raise DomainError("Bu so'rovga endi boshqa summa taklif qilib bo'lmaydi.")
    await ask_input(callback, state, Input.amount, "counter", debt_id, debt_id,
                    "Sizningcha, to'g'ri summa qancha? Raqam bilan yozing:")


@router.callback_query(F.data.startswith("d:cancel:"))
@callback_errors
async def debt_cancel_ask(callback: CallbackQuery) -> None:
    debt_id = callback_entity_id(callback)
    await callback.answer()
    await callback.message.answer(
        f"So'rov #{debt_id} bekor qilinsinmi? U tarixda «bekor qilingan» bo'lib qoladi.",
        reply_markup=kb.confirm("🚫 Ha, bekor qilish", f"d:cancelyes:{debt_id}", debt_id),
    )


@router.callback_query(F.data.startswith("d:cancelyes:"))
@callback_errors
async def debt_cancel(callback: CallbackQuery, session_factory: SessionFactory) -> None:
    async with session_factory() as session, session.begin():
        actor = await load_member(session, callback.from_user.id)
        debt = await cancel_debt(session, actor, callback_entity_id(callback))
        other_id = other_party_id(debt, actor.id)
        name = await name_for(session, other_id, actor.id)
        await notify(
            session, other_id,
            f"🚫 {name} {format_money(debt.amount, debt.currency)}lik qarz so'rovini bekor qildi.",
            f"debt:{debt.id}:cancelled", debt.id, "open",
        )
        text, markup = await debt_card(session, actor, debt)
    await show(callback, text, markup)


@router.callback_query(F.data.startswith("p:ok:"))
@callback_errors
async def counter_accept(callback: CallbackQuery, session_factory: SessionFactory) -> None:
    async with session_factory() as session, session.begin():
        actor = await load_member(session, callback.from_user.id)
        debt = await decide_proposal(session, actor, callback_entity_id(callback), True)
        other_id = other_party_id(debt, actor.id)
        name = await name_for(session, other_id, actor.id)
        await notify(
            session, other_id,
            f"✅ {name} siz taklif qilgan {format_money(debt.amount, debt.currency)} summani qabul qildi. Qarz kuchda.",
            f"debt:{debt.id}:counter:accepted", debt.id, "open",
        )
        text, markup = await debt_card(session, actor, debt)
    await show(callback, text, markup)


@router.callback_query(F.data.startswith("p:no:"))
@callback_errors
async def counter_reject_ask(callback: CallbackQuery, state: FSMContext, session_factory: SessionFactory) -> None:
    debt_id = callback_entity_id(callback)
    async with session_factory() as session:
        actor = await load_member(session, callback.from_user.id)
        debt = await debt_for_party(session, actor, debt_id)
        if debt.status != "DISPUTED" or debt.created_by_id != actor.id:
            raise DomainError("Bu taklifni endi rad etib bo'lmaydi.")
    await ask_input(callback, state, Input.reason, "reject_counter", debt_id, debt_id,
                    "Taklifni nega rad etyapsiz? Sababini yozing (majburiy):")


@router.callback_query(F.data.startswith("c:new:"))
@callback_errors
async def correction_ask(callback: CallbackQuery, state: FSMContext, session_factory: SessionFactory) -> None:
    debt_id = callback_entity_id(callback)
    async with session_factory() as session:
        actor = await load_member(session, callback.from_user.id)
        debt = await debt_for_party(session, actor, debt_id)
        if debt.status != "ACTIVE":
            raise DomainError("Faqat faol qarz summasini tuzatish mumkin.")
    await ask_input(callback, state, Input.amount, "correction", debt_id, debt_id,
                    "To'g'ri summa qancha bo'lishi kerak? Ikkinchi tomon rozi bo'lsagina o'zgaradi:")


@router.callback_query(F.data.startswith("c:ok:"))
@callback_errors
async def correction_accept(callback: CallbackQuery, session_factory: SessionFactory) -> None:
    async with session_factory() as session, session.begin():
        actor = await load_member(session, callback.from_user.id)
        proposal, debt = await decide_correction(session, actor, callback_entity_id(callback), True)
        name = await name_for(session, proposal.proposed_by_id, actor.id)
        await notify(
            session, proposal.proposed_by_id,
            f"✅ {name} summani {format_money(debt.amount, debt.currency)} ga tuzatishga rozi bo'ldi.",
            f"correction:{proposal.id}:accepted", debt.id, "open",
        )
        text, markup = await debt_card(session, actor, debt)
    await show(callback, text, markup)


@router.callback_query(F.data.startswith("c:no:"))
@callback_errors
async def correction_reject_ask(callback: CallbackQuery, state: FSMContext, session_factory: SessionFactory) -> None:
    proposal_id = callback_entity_id(callback)
    async with session_factory() as session:
        actor = await load_member(session, callback.from_user.id)
        proposal = await session.get(DebtProposal, proposal_id)
        if proposal is None or proposal.status != "PENDING" or proposal.proposed_by_id == actor.id:
            raise DomainError("Bu tuzatishni endi rad etib bo'lmaydi.")
        await debt_for_party(session, actor, proposal.debt_id)
    await ask_input(callback, state, Input.reason, "reject_correction", proposal_id, proposal.debt_id,
                    "Tuzatishni nega rad etyapsiz? Sababini yozing (majburiy):")


@router.callback_query(F.data.startswith("pay:new:"))
@callback_errors
async def payment_ask(callback: CallbackQuery, state: FSMContext, session_factory: SessionFactory) -> None:
    debt_id = callback_entity_id(callback)
    async with session_factory() as session:
        actor = await load_member(session, callback.from_user.id)
        debt = await debt_for_party(session, actor, debt_id)
        if debt.status != "ACTIVE":
            raise DomainError("To'lovni faqat faol qarzga yozish mumkin.")
    await ask_input(callback, state, Input.amount, "payment", debt_id, debt_id,
                    "Qancha qaytarildi? Ikkinchi tomon tasdiqlagach qoldiqdan ayriladi:")


@router.callback_query(F.data.startswith("pay:ok:") | F.data.startswith("pay:no:"))
@callback_errors
async def payment_decide(callback: CallbackQuery, session_factory: SessionFactory) -> None:
    confirm = callback.data.startswith("pay:ok:")
    async with session_factory() as session, session.begin():
        actor = await load_member(session, callback.from_user.id)
        payment = await decide_payment(session, actor, callback_entity_id(callback), confirm)
        debt = await session.get(Debt, payment.debt_id)
        name = await name_for(session, payment.recorded_by_id, actor.id)
        verdict = "tasdiqladi ✅" if confirm else "tasdiqlamadi ❌"
        extra = "\n🎉 Qarz to'liq yopildi." if debt.status == "COMPLETED" else ""
        await notify(
            session, payment.recorded_by_id,
            f"{name} {format_money(payment.amount, payment.currency)} to'lovni {verdict}{extra}",
            f"payment:{payment.id}:{payment.status.lower()}", debt.id, "open",
        )
        text, markup = await debt_card(session, actor, debt)
    await show(callback, text, markup)


@router.callback_query(F.data.startswith("f:ask:"))
@callback_errors
async def forgive_ask(callback: CallbackQuery) -> None:
    debt_id = callback_entity_id(callback)
    await callback.answer()
    await callback.message.answer(
        f"Qarz #{debt_id} ning qolgan qismini kechib yuborasizmi? Buni ortga qaytarib bo'lmaydi.",
        reply_markup=kb.confirm("🤲 Ha, kechaman", f"f:yes:{debt_id}", debt_id),
    )


@router.callback_query(F.data.startswith("f:yes:"))
@callback_errors
async def forgive(callback: CallbackQuery, session_factory: SessionFactory) -> None:
    async with session_factory() as session, session.begin():
        actor = await load_member(session, callback.from_user.id)
        debt, forgiven = await forgive_debt(session, actor, callback_entity_id(callback))
        name = await name_for(session, debt.debtor_id, actor.id)
        await notify(
            session, debt.debtor_id,
            f"🤲 {name} qolgan {format_money(forgiven, debt.currency)} qarzingizni kechib yubordi.",
            f"debt:{debt.id}:forgiven", debt.id, "open",
        )
        text, markup = await debt_card(session, actor, debt)
    await show(callback, text, markup)


@router.callback_query(F.data.startswith("r:send:"))
@callback_errors
async def remind(callback: CallbackQuery, session_factory: SessionFactory) -> None:
    async with session_factory() as session, session.begin():
        actor = await load_member(session, callback.from_user.id)
        await request_repayment(session, actor, callback_entity_id(callback), datetime.now(timezone.utc).date())
    await callback.answer("🔔 Eslatma yuborildi.", show_alert=True)


# --------------------------------------------------------------------------- free-text answers


@router.message(Input.reason, F.text)
async def reason_given(message: Message, state: FSMContext, session_factory: SessionFactory) -> None:
    data = await state.get_data()
    try:
        reason = clean_reason(message.text)
    except DomainError as error:
        await message.answer(str(error))  # stay in this step and let them write it again
        return
    await state.clear()
    try:
        async with session_factory() as session, session.begin():
            actor = await load_member(session, message.from_user.id)
            kind, record_id = data["kind"], data["id"]
            if kind == "reject_debt":
                debt = await decide_debt(session, actor, record_id, "reject", reason)
                recipient, key = debt.created_by_id, f"debt:{debt.id}:rejected"
                what = f"{format_money(debt.amount, debt.currency)}lik qarz so'rovingizni rad etdi"
            elif kind == "reject_counter":
                debt = await decide_proposal(session, actor, record_id, False, reason)
                recipient, key = other_party_id(debt, actor.id), f"debt:{debt.id}:counter:rejected"
                what = "siz taklif qilgan summani rad etdi. Qarz yozilmadi"
            elif kind == "reject_correction":
                proposal, debt = await decide_correction(session, actor, record_id, False, reason)
                recipient, key = proposal.proposed_by_id, f"correction:{proposal.id}:rejected"
                what = "summani tuzatish so'rovingizni rad etdi"
            else:
                raise DomainError("Noma'lum amal.")
            name = await name_for(session, recipient, actor.id)
            await notify(session, recipient, f"❌ {name} {what}.\n💬 Sabab: {reason}", key, debt.id, "open")
            text, markup = await debt_card(session, actor, debt)
    except DomainError as error:
        await message.answer(str(error))
        return
    await message.answer(text, reply_markup=markup)


@router.message(Input.amount, F.text)
async def amount_given(message: Message, state: FSMContext, session_factory: SessionFactory) -> None:
    data = await state.get_data()
    try:
        amount = parse_amount(message.text)
    except DomainError as error:
        await message.answer(str(error))
        return
    await state.clear()
    try:
        async with session_factory() as session, session.begin():
            actor = await load_member(session, message.from_user.id)
            kind, debt_id = data["kind"], data["id"]
            if kind == "counter":
                debt = await propose_amount(session, actor, debt_id, amount)
                recipient = debt.created_by_id
                name = await name_for(session, recipient, actor.id)
                await notify(
                    session, recipient,
                    f"✏️ {name} so'rovingizga rozi emas: {format_money(debt.amount, debt.currency)} o'rniga "
                    f"{format_money(debt.proposed_amount, debt.currency)} taklif qilmoqda.",
                    f"debt:{debt.id}:counter", debt.id, "proposal",
                )
                done = "✏️ Taklifingiz yuborildi."
            elif kind == "correction":
                proposal = await propose_correction(session, actor, debt_id, amount)
                debt = await session.get(Debt, debt_id)
                recipient = other_party_id(debt, actor.id)
                name = await name_for(session, recipient, actor.id)
                await notify(
                    session, recipient,
                    f"✏️ {name} qarz summasini {format_money(proposal.previous_amount, debt.currency)} dan "
                    f"{format_money(proposal.proposed_amount, debt.currency)} ga tuzatishni so'ramoqda.",
                    f"correction:{proposal.id}:new", debt.id, "correction", proposal.id,
                )
                done = "✏️ Tuzatish so'rovi yuborildi. Ikkinchi tomon rozi bo'lgach summa o'zgaradi."
            elif kind == "payment":
                payment = await create_payment(session, actor, debt_id, amount)
                debt = await session.get(Debt, debt_id)
                recipient = other_party_id(debt, actor.id)
                name = await name_for(session, recipient, actor.id)
                paid = "qaytarganini" if actor.id == payment.payer_id else "qaytarib olganini"
                await notify(
                    session, recipient,
                    f"💵 {name} {format_money(payment.amount, payment.currency)} {paid} yozdi. To'g'rimi?",
                    f"payment:{payment.id}:new", debt.id, "payment", payment.id,
                )
                done = "💵 To'lov yozildi. Ikkinchi tomon tasdiqlagach qoldiq kamayadi."
            else:
                raise DomainError("Noma'lum amal.")
            text, markup = await debt_card(session, actor, debt)
    except DomainError as error:
        await message.answer(str(error))
        return
    await message.answer(done)
    await message.answer(text, reply_markup=markup)


# --------------------------------------------------------------------------- shortcuts & fallbacks


@router.message(Command("pay"))
async def pay_command(message: Message, session_factory: SessionFactory) -> None:
    """/pay <debt_id> <amount> — record a repayment without opening the card."""
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) != 3 or not parts[1].isdecimal():
        await message.answer("Foydalanish: /pay <qarz raqami> <summa>, masalan: /pay 12 50000")
        return
    try:
        async with session_factory() as session, session.begin():
            actor = await load_member(session, message.from_user.id)
            payment = await create_payment(session, actor, int(parts[1]), parts[2])
            debt = await session.get(Debt, payment.debt_id)
            recipient = other_party_id(debt, actor.id)
            name = await name_for(session, recipient, actor.id)
            await notify(
                session, recipient,
                f"💵 {name} #{debt.id} qarz bo'yicha {format_money(payment.amount, payment.currency)} to'lov yozdi. "
                "To'g'rimi?",
                f"payment:{payment.id}:new", debt.id, "payment", payment.id,
            )
            recipient_name = await display_name(session, actor, recipient)
    except DomainError as error:
        await message.answer(str(error))
        return
    await message.answer(f"💵 To'lov #{payment.id} tasdiqlash uchun {recipient_name}ga yuborildi.")


@router.message(F.users_shared)
async def stray_shared_user(message: Message) -> None:
    await message.answer("Qarz qo'shish uchun menyudan «➕ Qarz qo'shish» ni bosing.", reply_markup=ReplyKeyboardRemove())


@router.callback_query()
async def stale_button(callback: CallbackQuery) -> None:
    await callback.answer("Bu tugma eskirgan. /menu ni bosing.", show_alert=True)


@router.message()
async def fallback(message: Message) -> None:
    await message.answer("Menyu uchun /menu ni bosing.", reply_markup=kb.MAIN_MENU)
