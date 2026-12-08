"""Inline and reply keyboards. Callback data is short: "<area>:<action>[:<id>]".

Every handler re-checks who pressed a button; the data only says what was asked.
"""

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    KeyboardButtonRequestUsers,
    ReplyKeyboardMarkup,
)

PICK_REQUEST_ID = 1
CANCEL_TEXT = "❌ Bekor qilish"
CURRENCIES = ("UZS", "USD", "EUR", "RUB")


def button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def inline(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[row for row in rows if row])


MAIN_MENU = inline(
    [button("➕ Qarz qo'shish", "m:add")],
    [button("📒 Ochiq qarzlar", "m:open"), button("📊 Balans", "m:balance")],
    [button("📜 Yopilgan qarzlar", "m:closed"), button("⚙️ Sozlamalar", "m:settings")],
)

BACK_TO_MENU = inline([button("🏠 Menyu", "m:home")])

DIRECTION = inline(
    [button("📤 Men qarz berdim", "n:dir:lend")],
    [button("📥 Men qarz oldim", "n:dir:borrow")],
    [button(CANCEL_TEXT, "n:abort")],
)


def pick_person() -> ReplyKeyboardMarkup:
    """Telegram's own contact picker: the bot receives only the chosen person's ID and name."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(
                    text="👤 Kontaktlardan tanlash",
                    request_users=KeyboardButtonRequestUsers(
                        request_id=PICK_REQUEST_ID, user_is_bot=False, max_quantity=1, request_name=True
                    ),
                )
            ],
            [KeyboardButton(text=CANCEL_TEXT)],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def recent_contacts(contacts: list[tuple[int, str]]) -> InlineKeyboardMarkup | None:
    if not contacts:
        return None
    rows = [[button(f"👤 {alias}", f"n:pick:{user_id}")] for user_id, alias in contacts]
    return inline(*rows)


def keep_alias(name: str) -> InlineKeyboardMarkup:
    return inline([button(f"✅ «{name[:40]}» bo'lib qolsin", "n:alias:keep")])


def currencies() -> InlineKeyboardMarkup:
    return inline([button(code, f"n:cur:{code}") for code in CURRENCIES])


SKIP_DESCRIPTION = inline([button("⏭ Izohsiz", "n:desc:skip")])
CONFIRM_NEW_DEBT = inline([button("✅ Yuborish", "n:send"), button(CANCEL_TEXT, "n:abort")])


def share_link(url: str, text: str) -> InlineKeyboardMarkup:
    from urllib.parse import quote

    share = f"https://t.me/share/url?url={quote(url, safe='')}&text={quote(text, safe='')}"
    return inline([InlineKeyboardButton(text="📨 Havolani yuborish", url=share)], [button("🏠 Menyu", "m:home")])


def debt_request(debt_id: int) -> InlineKeyboardMarkup:
    return inline(
        [button("✅ Tasdiqlash", f"d:ok:{debt_id}"), button("❌ Rad etish", f"d:no:{debt_id}")],
        [button("✏️ Boshqa summa", f"d:counter:{debt_id}")],
    )


def counter_decision(debt_id: int) -> InlineKeyboardMarkup:
    return inline([button("✅ Qabul qilish", f"p:ok:{debt_id}"), button("❌ Rad etish", f"p:no:{debt_id}")])


def payment_decision(payment_id: int) -> InlineKeyboardMarkup:
    return inline([button("✅ Oldim", f"pay:ok:{payment_id}"), button("❌ Olmadim", f"pay:no:{payment_id}")])


def correction_decision(proposal_id: int) -> InlineKeyboardMarkup:
    return inline([button("✅ Roziman", f"c:ok:{proposal_id}"), button("❌ Rad etish", f"c:no:{proposal_id}")])


def open_debt(debt_id: int) -> InlineKeyboardMarkup:
    return inline([button("📄 Qarzni ochish", f"d:open:{debt_id}")])


def confirm(yes_text: str, yes_data: str, debt_id: int) -> InlineKeyboardMarkup:
    return inline([button(yes_text, yes_data), button("↩️ Yo'q", f"d:open:{debt_id}")])


def settings(reminders_on: bool) -> InlineKeyboardMarkup:
    toggle = (
        button("🔕 Eslatmalarni o'chirish", "s:rem:off")
        if reminders_on
        else button("🔔 Eslatmalarni yoqish", "s:rem:on")
    )
    return inline([toggle], [button("🏠 Menyu", "m:home")])


def for_notification(keyboard_type: str | None, debt_id: int | None, ref_id: int | None) -> InlineKeyboardMarkup | None:
    """Keyboards attached to queued notifications (see reminders.deliver_pending_notifications)."""
    if keyboard_type == "debt" and debt_id:
        return debt_request(debt_id)
    if keyboard_type == "proposal" and debt_id:
        return counter_decision(debt_id)
    if keyboard_type == "payment" and ref_id:
        return payment_decision(ref_id)
    if keyboard_type == "correction" and ref_id:
        return correction_decision(ref_id)
    if keyboard_type == "open" and debt_id:
        return open_debt(debt_id)
    return None
