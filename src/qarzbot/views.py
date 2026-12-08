"""Texts shown to a member. Each view is built for one viewer: names are the
viewer's own aliases, and buttons depend on the viewer's role in the debt."""

from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram.types import InlineKeyboardMarkup
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from qarzbot import keyboards as kb
from qarzbot.models import Debt, Payment, User
from qarzbot.services import (
    Balance,
    display_name,
    format_money,
    other_party_id,
    outstanding_balance,
    pending_correction,
    pending_payments_for,
)

TIMEZONE = ZoneInfo("Asia/Tashkent")

DEBT_STATUS = {
    "PENDING": "⏳ Tasdiq kutilmoqda",
    "DISPUTED": "✏️ Boshqa summa taklif qilingan",
    "ACTIVE": "🟢 Faol",
    "REJECTED": "❌ Rad etilgan",
    "CANCELLED": "🚫 Bekor qilingan",
    "COMPLETED": "✅ To'liq qaytarilgan",
    "FORGIVEN": "🤲 Kechib yuborilgan",
}
PAYMENT_STATUS = {"PENDING": "⏳", "CONFIRMED": "✅", "REJECTED": "❌", "CANCELLED": "🚫"}


def local_date(moment: datetime) -> str:
    return moment.astimezone(TIMEZONE).strftime("%d.%m.%Y")


async def parties(session: AsyncSession, viewer: User, debt: Debt) -> tuple[str, str]:
    """(lender, borrower) names as the viewer knows them."""
    other = await display_name(session, viewer, other_party_id(debt, viewer.id))
    return ("Siz", other) if debt.creditor_id == viewer.id else (other, "Siz")


async def debt_line(session: AsyncSession, viewer: User, debt: Debt) -> str:
    other = await display_name(session, viewer, other_party_id(debt, viewer.id))
    arrow = "📤" if debt.creditor_id == viewer.id else "📥"
    amount = await outstanding_balance(session, debt) if debt.status == "ACTIVE" else debt.amount
    return f"{arrow} {other} · {format_money(amount, debt.currency)}"


async def debt_card(session: AsyncSession, viewer: User, debt: Debt) -> tuple[str, InlineKeyboardMarkup]:
    lender, borrower = await parties(session, viewer, debt)
    lines = [
        f"📄 Qarz #{debt.id}",
        f"📤 Qarz bergan: {lender}",
        f"📥 Qarz olgan: {borrower}",
        f"💰 Summa: {format_money(debt.amount, debt.currency)}",
    ]
    if debt.original_amount != debt.amount:
        lines.append(f"   (dastlab so'ralgan: {format_money(debt.original_amount, debt.currency)})")
    if debt.status in ("ACTIVE", "COMPLETED", "FORGIVEN"):
        lines.append(f"📉 Qoldiq: {format_money(await outstanding_balance(session, debt), debt.currency)}")
    if debt.description:
        lines.append(f"📝 Izoh: {debt.description}")
    lines.append(f"📌 Holat: {DEBT_STATUS.get(debt.status, debt.status)}")
    lines.append(f"📅 Yozilgan: {local_date(debt.created_at)}")
    if debt.decision_reason:
        lines.append(f"💬 Rad etish sababi: {debt.decision_reason}")
    if debt.status == "DISPUTED" and debt.proposed_amount is not None:
        lines.append(f"✏️ Taklif qilingan summa: {format_money(debt.proposed_amount, debt.currency)}")

    correction = await pending_correction(session, debt.id) if debt.status == "ACTIVE" else None
    if correction is not None:
        by = "siz" if correction.proposed_by_id == viewer.id else "ikkinchi tomon"
        lines.append(
            f"✏️ Summani {format_money(correction.proposed_amount, debt.currency)} ga "
            f"tuzatish so'ralgan ({by}), javob kutilmoqda."
        )

    payments = list(
        await session.scalars(select(Payment).where(Payment.debt_id == debt.id).order_by(Payment.id.desc()).limit(5))
    )
    if payments:
        lines.append("\n💵 To'lovlar:")
        for payment in reversed(payments):
            lines.append(
                f"  {PAYMENT_STATUS.get(payment.status, '')} #{payment.id} "
                f"{format_money(payment.amount, payment.currency)} · {local_date(payment.created_at)}"
            )

    return "\n".join(lines), await debt_actions(session, viewer, debt, correction)


async def debt_actions(session: AsyncSession, viewer: User, debt: Debt, correction) -> InlineKeyboardMarkup:
    b = kb.button
    is_creator = debt.created_by_id == viewer.id
    is_creditor = debt.creditor_id == viewer.id
    rows: list[list] = []
    if debt.status == "PENDING":
        if is_creator:
            rows.append([b("🚫 So'rovni bekor qilish", f"d:cancel:{debt.id}")])
        else:
            rows.extend(kb.debt_request(debt.id).inline_keyboard)
    elif debt.status == "DISPUTED" and is_creator:
        rows.extend(kb.counter_decision(debt.id).inline_keyboard)
        rows.append([b("🚫 So'rovni bekor qilish", f"d:cancel:{debt.id}")])
    elif debt.status == "ACTIVE":
        for payment in (await pending_payments_for(session, viewer, debt.id))[:3]:
            rows.append(
                [
                    b(f"✅ #{payment.id} oldim", f"pay:ok:{payment.id}"),
                    b(f"❌ #{payment.id} olmadim", f"pay:no:{payment.id}"),
                ]
            )
        if correction is not None and correction.proposed_by_id != viewer.id:
            rows.extend(kb.correction_decision(correction.id).inline_keyboard)
        rows.append([b("💵 To'lov yozish", f"pay:new:{debt.id}")])
        if correction is None:
            rows.append([b("✏️ Summani tuzatish", f"c:new:{debt.id}")])
        if is_creditor:
            rows.append([b("🔔 Eslatma yuborish", f"r:send:{debt.id}"), b("🤲 Kechib yuborish", f"f:ask:{debt.id}")])
    rows.append([b("📒 Ro'yxat", "m:open"), b("🏠 Menyu", "m:home")])
    return kb.inline(*rows)


def balance_text(summary: dict[str, Balance]) -> str:
    if not summary:
        return "📊 Tasdiqlangan ochiq qarzlar yo'q."
    lines = ["📊 Balans (faqat tasdiqlangan qarzlar):"]
    for currency, balance in summary.items():
        sign = "+" if balance.net > 0 else ""
        lines += [
            f"\n{currency}",
            f"  📤 Sizdan qarzdorlar: {format_money(balance.owed_to_me, currency)}",
            f"  📥 Siz qarzdorsiz: {format_money(balance.i_owe, currency)}",
            f"  ⚖️ Sof: {sign}{format_money(balance.net, currency)}",
        ]
    return "\n".join(lines)
