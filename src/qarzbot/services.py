"""Business rules. Every financial operation is validated and authorized here.

Handlers only collect input and show results; they never change financial
records directly. Each function expects to run inside the caller's transaction
and locks the rows it changes (SELECT ... FOR UPDATE on PostgreSQL).
"""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import random
import secrets

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from qarzbot.models import (
    AuditLog,
    Contact,
    Debt,
    DebtProposal,
    Invitation,
    Notification,
    Payment,
    User,
)

REMINDER_INTERVALS = ("2d", "3d", "4d", "1w", "2w", "1m", "2m")
OPEN_DEBT_STATUSES = ("PENDING", "DISPUTED", "ACTIVE")
CLOSED_DEBT_STATUSES = ("REJECTED", "CANCELLED", "COMPLETED", "FORGIVEN")
MAX_AMOUNT = Decimal("9999999999999999.99")
MIN_REASON_LENGTH = 3
MAX_REASON_LENGTH = 500
MAX_ALIAS_LENGTH = 64


class DomainError(ValueError):
    """A rule was broken. The message is safe to show to the user."""


# --------------------------------------------------------------------------- validation


def require_member(actor: User | None) -> User:
    """Reject unregistered, not-yet-registered or deactivated people."""
    if actor is None or not actor.is_member:
        raise DomainError("Siz bu botning faol a'zosi emassiz.")
    return actor


def parse_amount(value: str | Decimal) -> Decimal:
    """Parse money. Accepts "100000", "100 000" and "99.50"; rejects commas."""
    if isinstance(value, str):
        value = value.strip().replace(" ", "").replace(" ", "").replace("_", "")
        if "," in value:
            raise DomainError("Summani vergulsiz yozing, masalan: 100000 yoki 100 000 yoki 99.50")
    try:
        raw_amount = Decimal(value)
    except (InvalidOperation, ValueError):
        raise DomainError("Summa raqam bo'lishi kerak, masalan: 100000") from None
    if raw_amount.is_finite() and raw_amount.as_tuple().exponent < -2:
        raise DomainError("Summada verguldan keyin ko'pi bilan 2 ta raqam bo'lishi mumkin.")
    try:
        amount = raw_amount.quantize(Decimal("0.01"))
    except InvalidOperation:
        raise DomainError("Summa juda katta.") from None
    if not amount.is_finite() or amount <= 0 or amount > MAX_AMOUNT:
        raise DomainError("Summa noldan katta bo'lishi kerak.")
    return amount


def parse_currency(value: str) -> str:
    currency = value.strip().upper()
    if len(currency) != 3 or not currency.isascii() or not currency.isalpha():
        raise DomainError("Valyuta 3 ta lotin harfidan iborat bo'lsin, masalan: UZS, USD.")
    return currency


def clean_reason(value: str | None) -> str:
    reason = (value or "").strip()
    if len(reason) < MIN_REASON_LENGTH:
        raise DomainError("Sababini yozing (kamida 3 ta belgi).")
    if len(reason) > MAX_REASON_LENGTH:
        raise DomainError(f"Sabab {MAX_REASON_LENGTH} belgidan oshmasin.")
    return reason


def clean_alias(value: str) -> str:
    alias = " ".join(value.split())
    if not alias:
        raise DomainError("Ism bo'sh bo'lmasin.")
    if len(alias) > MAX_ALIAS_LENGTH:
        raise DomainError(f"Ism {MAX_ALIAS_LENGTH} belgidan oshmasin.")
    return alias


def format_money(amount: Decimal, currency: str) -> str:
    """100000.00 UZS -> "100 000 so'm"; 12.50 USD -> "12.50 USD"."""
    whole = amount == amount.to_integral_value()
    text = f"{amount:,.0f}" if whole else f"{amount:,.2f}"
    text = text.replace(",", " ")
    return f"{text} so'm" if currency == "UZS" else f"{text} {currency}"


def _audit(session: AsyncSession, actor: User, action: str, entity: str, entity_id: int, details: str = "") -> None:
    session.add(
        AuditLog(actor_id=actor.id, action=action, entity_type=entity, entity_id=entity_id, details=details)
    )


def _party(debt: Debt, actor: User) -> bool:
    return actor.id in (debt.creditor_id, debt.debtor_id)


def other_party_id(debt: Debt, user_id: int) -> int:
    return debt.debtor_id if user_id == debt.creditor_id else debt.creditor_id


async def _lock_debt(session: AsyncSession, debt_id: int) -> Debt:
    debt = await session.scalar(
        select(Debt).where(Debt.id == debt_id).with_for_update().execution_options(populate_existing=True)
    )
    if debt is None:
        raise DomainError("Qarz topilmadi.")
    return debt


# --------------------------------------------------------------------------- reminders


def add_calendar_interval(moment: datetime, interval: str) -> datetime:
    if interval in {"2d", "3d", "4d"}:
        return moment + timedelta(days=int(interval[:-1]))
    if interval == "1w":
        return moment + timedelta(weeks=1)
    if interval == "2w":
        return moment + timedelta(weeks=2)
    months = {"1m": 1, "2m": 2}.get(interval)
    if months is None:
        raise ValueError(f"Unknown reminder interval: {interval}")
    month_index = moment.month - 1 + months
    year = moment.year + month_index // 12
    month = month_index % 12 + 1
    return moment.replace(year=year, month=month, day=min(moment.day, monthrange(year, month)[1]))


def next_reminder_after(moment: datetime) -> datetime:
    return add_calendar_interval(moment, random.choice(REMINDER_INTERVALS))


# --------------------------------------------------------------------------- members


async def register_invitation(session: AsyncSession, actor: User, hours: int = 48) -> str:
    require_member(actor)
    if hours <= 0:
        raise DomainError("Taklif muddati musbat bo'lishi kerak.")
    token = secrets.token_urlsafe(32)
    invitation = Invitation(
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        created_by_id=actor.id,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=hours),
    )
    session.add(invitation)
    await session.flush()
    _audit(session, actor, "INVITATION_CREATED", "invitation", invitation.id)
    return token


async def _user_by_telegram_id(session: AsyncSession, telegram_id: int) -> User | None:
    return await session.scalar(select(User).where(User.telegram_id == telegram_id).with_for_update())


def _mark_registered(user: User, first_name: str, now: datetime) -> None:
    user.registered_at = now
    user.first_name = (first_name or user.first_name)[:128]


async def consume_invitation(session: AsyncSession, telegram_id: int, first_name: str, token: str) -> User:
    """Register someone with an owner's invitation link."""
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    invitation = await session.scalar(
        select(Invitation).where(Invitation.token_hash == token_hash).with_for_update()
    )
    now = datetime.now(timezone.utc)
    if invitation is None or invitation.used_at is not None or invitation.expires_at <= now:
        raise DomainError("Taklif havolasi noto'g'ri, muddati o'tgan yoki ishlatilgan.")
    user = await _user_by_telegram_id(session, telegram_id)
    if user is not None and not user.is_active:
        raise DomainError("Bu akkaunt faolsizlantirilgan.")
    if user is None:
        user = User(telegram_id=telegram_id, first_name=(first_name or "A'zo")[:128])
        session.add(user)
    if user.registered_at is None:
        _mark_registered(user, first_name, now)
    await session.flush()
    invitation.used_at = now
    _audit(session, user, "USER_REGISTERED", "user", user.id, "via=invitation")
    return user


async def register_by_debt(session: AsyncSession, telegram_id: int, first_name: str) -> User | None:
    """Register a person who was picked as a debt counterparty and now pressed /start.

    The link between the debt and the person is their Telegram ID, which Telegram
    itself vouches for, so no secret token is needed. Returns None when there is
    no open debt waiting for this person.
    """
    user = await _user_by_telegram_id(session, telegram_id)
    if user is None or user.registered_at is not None:
        return None
    if not user.is_active:
        raise DomainError("Bu akkaunt faolsizlantirilgan.")
    waiting = await session.scalar(
        select(func.count(Debt.id)).where(
            or_(Debt.creditor_id == user.id, Debt.debtor_id == user.id),
            Debt.status.in_(OPEN_DEBT_STATUSES),
        )
    )
    if not waiting:
        return None
    _mark_registered(user, first_name, datetime.now(timezone.utc))
    _audit(session, user, "USER_REGISTERED", "user", user.id, "via=debt")
    return user


async def remember_contact(
    session: AsyncSession, owner: User, telegram_id: int, first_name: str | None, alias: str | None = None
) -> User:
    """Save a person picked from the owner's Telegram contacts under a private name.

    The picked person gets a placeholder account (not registered) if they have
    never used the bot. Nothing about them is shown to anyone else.
    """
    require_member(owner)
    if telegram_id == owner.telegram_id:
        raise DomainError("O'zingizni tanlay olmaysiz.")
    user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
    if user is None:
        user = User(telegram_id=telegram_id, first_name=(first_name or "Foydalanuvchi")[:128])
        session.add(user)
        await session.flush()
    elif not user.is_active:
        raise DomainError("Bu odam botdan chiqarilgan.")
    contact = await session.scalar(
        select(Contact).where(Contact.owner_id == owner.id, Contact.user_id == user.id)
    )
    if contact is None:
        session.add(Contact(owner_id=owner.id, user_id=user.id, alias=clean_alias(alias or first_name or user.first_name)))
    elif alias:
        contact.alias = clean_alias(alias)  # picking the same person again keeps the saved name
    return user


async def rename_contact(session: AsyncSession, owner: User, user_id: int, alias: str) -> None:
    require_member(owner)
    contact = await session.scalar(
        select(Contact).where(Contact.owner_id == owner.id, Contact.user_id == user_id)
    )
    if contact is None:
        raise DomainError("Kontakt topilmadi.")
    contact.alias = clean_alias(alias)


async def contact_user(session: AsyncSession, owner: User, user_id: int) -> User:
    """The person behind one of the owner's own contacts; anything else is refused."""
    user = await session.scalar(
        select(User)
        .join(Contact, Contact.user_id == User.id)
        .where(Contact.owner_id == owner.id, Contact.user_id == user_id, User.is_active.is_(True))
    )
    if user is None:
        raise DomainError("Bu odam kontaktlaringiz orasida yo'q.")
    return user


async def recent_contacts(session: AsyncSession, owner: User, limit: int = 8) -> list[Contact]:
    return list(
        await session.scalars(
            select(Contact).where(Contact.owner_id == owner.id).order_by(Contact.created_at.desc()).limit(limit)
        )
    )


async def display_name(session: AsyncSession, viewer: User, user_id: int) -> str:
    """The viewer's own name for a person, falling back to the Telegram first name."""
    alias = await session.scalar(
        select(Contact.alias).where(Contact.owner_id == viewer.id, Contact.user_id == user_id)
    )
    if alias:
        return alias
    user = await session.get(User, user_id)
    return user.first_name if user else "A'zo"


# --------------------------------------------------------------------------- debts


async def create_debt(
    session: AsyncSession,
    actor: User,
    other_user_id: int,
    amount: str | Decimal,
    currency: str,
    description: str,
    actor_is_creditor: bool,
) -> Debt:
    require_member(actor)
    amount = parse_amount(amount)
    currency = parse_currency(currency)
    description = description.strip()
    if len(description) > 500:
        raise DomainError("Izoh 500 belgidan oshmasin.")
    other = await contact_user(session, actor, other_user_id)
    if other.id == actor.id:
        raise DomainError("O'zingiz bilan qarz yozib bo'lmaydi.")
    # Serialize debt creation per pair of people, so a double tap cannot slip past
    # the duplicate check below in two parallel transactions.
    await session.scalars(
        select(User.id).where(User.id.in_((actor.id, other.id))).order_by(User.id).with_for_update()
    )
    creditor_id, debtor_id = (actor.id, other.id) if actor_is_creditor else (other.id, actor.id)
    duplicate = await session.scalar(
        select(Debt.id).where(
            Debt.creditor_id == creditor_id,
            Debt.debtor_id == debtor_id,
            Debt.amount == amount,
            Debt.currency == currency,
            Debt.status.in_(OPEN_DEBT_STATUSES),
        )
    )
    if duplicate is not None:
        raise DomainError(f"Xuddi shunday ochiq qarz allaqachon bor (#{duplicate}).")
    debt = Debt(
        creditor_id=creditor_id,
        debtor_id=debtor_id,
        created_by_id=actor.id,
        amount=amount,
        original_amount=amount,
        currency=currency,
        description=description,
        status="PENDING",
    )
    session.add(debt)
    await session.flush()
    _audit(
        session, actor, "DEBT_CREATED", "debt", debt.id,
        f"amount={amount} {currency}; creditor_id={creditor_id}; debtor_id={debtor_id}",
    )
    return debt


async def decide_debt(
    session: AsyncSession, actor: User, debt_id: int, action: str, reason: str | None = None
) -> Debt:
    """The other party confirms or rejects a new debt. Rejection needs a reason."""
    require_member(actor)
    if action not in {"confirm", "reject"}:
        raise DomainError("Noma'lum amal.")
    debt = await _lock_debt(session, debt_id)
    if debt.status != "PENDING" or actor.id == debt.created_by_id or not _party(debt, actor):
        raise DomainError("Bu so'rovni faqat ikkinchi tomon hal qila oladi, va u hali kutilayotgan bo'lishi kerak.")
    now = datetime.now(timezone.utc)
    if action == "confirm":
        debt.status = "ACTIVE"
        debt.next_reminder_at = next_reminder_after(now)
        details = f"amount={debt.amount} {debt.currency}"
    else:
        debt.decision_reason = clean_reason(reason)
        debt.status = "REJECTED"
        details = f"amount={debt.amount} {debt.currency}; reason={debt.decision_reason}"
    debt.updated_at = now
    _audit(session, actor, f"DEBT_{debt.status}", "debt", debt.id, details)
    return debt


async def cancel_debt(session: AsyncSession, actor: User, debt_id: int) -> Debt:
    """The creator withdraws a request that has not been agreed yet."""
    require_member(actor)
    debt = await _lock_debt(session, debt_id)
    if debt.created_by_id != actor.id or debt.status not in ("PENDING", "DISPUTED"):
        raise DomainError("Faqat o'zingiz yaratgan va hali tasdiqlanmagan qarzni bekor qila olasiz.")
    await _close_pending_proposals(session, debt, actor, "CANCELLED")
    debt.status = "CANCELLED"
    debt.proposed_amount = None
    debt.proposed_by_id = None
    debt.updated_at = datetime.now(timezone.utc)
    _audit(session, actor, "DEBT_CANCELLED", "debt", debt.id, f"amount={debt.amount} {debt.currency}")
    return debt


async def _close_pending_proposals(session: AsyncSession, debt: Debt, actor: User, status: str) -> None:
    proposals = await session.scalars(
        select(DebtProposal)
        .where(DebtProposal.debt_id == debt.id, DebtProposal.status == "PENDING")
        .with_for_update()
    )
    now = datetime.now(timezone.utc)
    for proposal in proposals:
        proposal.status = status
        proposal.decided_by_id = actor.id
        proposal.decided_at = now


async def propose_amount(session: AsyncSession, actor: User, debt_id: int, amount: str | Decimal) -> Debt:
    """The other party disagrees with a new request and offers another amount."""
    require_member(actor)
    amount = parse_amount(amount)
    debt = await _lock_debt(session, debt_id)
    if debt.status != "PENDING" or actor.id == debt.created_by_id or not _party(debt, actor):
        raise DomainError("Boshqa summani faqat ikkinchi tomon, so'rov kutilayotganda taklif qila oladi.")
    if amount == debt.amount:
        raise DomainError("Taklif qilingan summa so'ralgan summadan farq qilishi kerak.")
    debt.proposed_amount = amount
    debt.proposed_by_id = actor.id
    debt.status = "DISPUTED"
    debt.updated_at = datetime.now(timezone.utc)
    session.add(
        DebtProposal(
            debt_id=debt.id,
            kind="COUNTER",
            proposed_by_id=actor.id,
            previous_amount=debt.amount,
            proposed_amount=amount,
            status="PENDING",
        )
    )
    _audit(
        session, actor, "DEBT_AMOUNT_PROPOSED", "debt", debt.id,
        f"previous_amount={debt.amount} {debt.currency}; proposed_amount={amount} {debt.currency}",
    )
    return debt


async def decide_proposal(
    session: AsyncSession, actor: User, debt_id: int, accept: bool, reason: str | None = None
) -> Debt:
    """The creator accepts or rejects a counterproposal. Rejection needs a reason."""
    require_member(actor)
    debt = await _lock_debt(session, debt_id)
    if debt.status != "DISPUTED" or debt.created_by_id != actor.id:
        raise DomainError("Qarshi taklifni faqat so'rovni yaratgan odam hal qiladi.")
    if debt.proposed_amount is None:
        raise DomainError("Qarshi taklif topilmadi.")
    now = datetime.now(timezone.utc)
    clean = None if accept else clean_reason(reason)
    # Build the audit text before any field changes, so it records the real values.
    audit_details = (
        f"previous_amount={debt.amount} {debt.currency}; "
        f"proposed_amount={debt.proposed_amount} {debt.currency}"
    )
    proposal = await session.scalar(
        select(DebtProposal)
        .where(DebtProposal.debt_id == debt.id, DebtProposal.status == "PENDING")
        .order_by(DebtProposal.id.desc())
        .with_for_update()
    )
    if proposal is not None:
        proposal.status = "ACCEPTED" if accept else "REJECTED"
        proposal.decided_by_id = actor.id
        proposal.decided_at = now
        proposal.decision_reason = clean
    if accept:
        debt.amount = debt.proposed_amount
        debt.status = "ACTIVE"
        debt.next_reminder_at = next_reminder_after(now)
    else:
        debt.status = "REJECTED"
        debt.decision_reason = clean
        audit_details += f"; reason={clean}"
    debt.proposed_amount = None
    debt.proposed_by_id = None
    debt.updated_at = now
    _audit(
        session, actor, "DEBT_PROPOSAL_ACCEPTED" if accept else "DEBT_PROPOSAL_REJECTED",
        "debt", debt.id, audit_details,
    )
    return debt


async def forgive_debt(session: AsyncSession, actor: User, debt_id: int) -> tuple[Debt, Decimal]:
    """The creditor writes off what is left. Only the creditor may do this alone,
    because it can only ever favour the debtor."""
    require_member(actor)
    debt = await _lock_debt(session, debt_id)
    if debt.creditor_id != actor.id or debt.status != "ACTIVE":
        raise DomainError("Faqat qarz bergan odam faol qarzni kechib yubora oladi.")
    forgiven = await outstanding_balance(session, debt)
    pending_payments = await session.scalars(
        select(Payment).where(Payment.debt_id == debt.id, Payment.status == "PENDING").with_for_update()
    )
    for payment in pending_payments:
        payment.status = "CANCELLED"
    await _close_pending_proposals(session, debt, actor, "CANCELLED")
    debt.status = "FORGIVEN"
    debt.next_reminder_at = None
    debt.updated_at = datetime.now(timezone.utc)
    _audit(session, actor, "DEBT_FORGIVEN", "debt", debt.id, f"forgiven={forgiven} {debt.currency}")
    return debt, forgiven


async def pending_correction(session: AsyncSession, debt_id: int) -> DebtProposal | None:
    return await session.scalar(
        select(DebtProposal).where(
            DebtProposal.debt_id == debt_id,
            DebtProposal.kind == "CORRECTION",
            DebtProposal.status == "PENDING",
        )
    )


async def propose_correction(
    session: AsyncSession, actor: User, debt_id: int, new_amount: str | Decimal
) -> DebtProposal:
    """Either party asks to fix the amount of an active debt; the other must agree."""
    require_member(actor)
    new_amount = parse_amount(new_amount)
    debt = await _lock_debt(session, debt_id)
    if debt.status != "ACTIVE" or not _party(debt, actor):
        raise DomainError("Summani faqat faol qarz tomonlari tuzatishni so'ray oladi.")
    if await pending_correction(session, debt.id) is not None:
        raise DomainError("Bu qarz bo'yicha tuzatish so'rovi allaqachon kutilmoqda.")
    if new_amount == debt.amount:
        raise DomainError("Yangi summa hozirgisidan farq qilishi kerak.")
    paid = await _sum_payments(session, debt.id, "CONFIRMED")
    pending = await _sum_payments(session, debt.id, "PENDING")
    if new_amount < paid + pending:
        raise DomainError(
            f"Yangi summa to'langan va kutilayotgan to'lovlardan kam bo'lmasin "
            f"({format_money(paid + pending, debt.currency)})."
        )
    proposal = DebtProposal(
        debt_id=debt.id,
        kind="CORRECTION",
        proposed_by_id=actor.id,
        previous_amount=debt.amount,
        proposed_amount=new_amount,
        status="PENDING",
    )
    session.add(proposal)
    await session.flush()
    _audit(
        session, actor, "DEBT_CORRECTION_PROPOSED", "debt", debt.id,
        f"previous_amount={debt.amount} {debt.currency}; proposed_amount={new_amount} {debt.currency}",
    )
    return proposal


async def decide_correction(
    session: AsyncSession, actor: User, proposal_id: int, accept: bool, reason: str | None = None
) -> tuple[DebtProposal, Debt]:
    require_member(actor)
    head = await session.get(DebtProposal, proposal_id)
    if head is None:
        raise DomainError("Tuzatish so'rovi topilmadi.")
    debt = await _lock_debt(session, head.debt_id)  # lock order: debt, then proposal
    proposal = await session.scalar(
        select(DebtProposal)
        .where(DebtProposal.id == proposal_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        proposal.kind != "CORRECTION"
        or proposal.status != "PENDING"
        or proposal.proposed_by_id == actor.id
        or not _party(debt, actor)
        or debt.status != "ACTIVE"
    ):
        raise DomainError("Bu tuzatishni faqat ikkinchi tomon, u kutilayotganda hal qila oladi.")
    now = datetime.now(timezone.utc)
    proposal.decided_by_id = actor.id
    proposal.decided_at = now
    details = (
        f"previous_amount={proposal.previous_amount} {debt.currency}; "
        f"proposed_amount={proposal.proposed_amount} {debt.currency}"
    )
    if accept:
        proposal.status = "ACCEPTED"
        debt.amount = proposal.proposed_amount
        debt.updated_at = now
        if await outstanding_balance(session, debt) == 0:
            debt.status = "COMPLETED"
            debt.next_reminder_at = None
    else:
        proposal.status = "REJECTED"
        proposal.decision_reason = clean_reason(reason)
        details += f"; reason={proposal.decision_reason}"
    _audit(session, actor, f"DEBT_CORRECTION_{proposal.status}", "debt", debt.id, details)
    return proposal, debt


async def debt_for_party(session: AsyncSession, actor: User, debt_id: int) -> Debt:
    """Read access: only the two parties may see a debt."""
    require_member(actor)
    debt = await session.get(Debt, debt_id)
    if debt is None or not _party(debt, actor):
        raise DomainError("Qarz topilmadi.")
    return debt


async def list_debts(session: AsyncSession, actor: User, closed: bool = False, limit: int = 20) -> list[Debt]:
    statuses = CLOSED_DEBT_STATUSES if closed else OPEN_DEBT_STATUSES
    return list(
        await session.scalars(
            select(Debt)
            .where(or_(Debt.creditor_id == actor.id, Debt.debtor_id == actor.id), Debt.status.in_(statuses))
            .order_by(Debt.updated_at.desc())
            .limit(limit)
        )
    )


async def awaiting_my_answer(session: AsyncSession, actor: User) -> list[Debt]:
    """New requests and counterproposals that wait for this member's decision."""
    return list(
        await session.scalars(
            select(Debt)
            .where(
                or_(
                    (Debt.status == "PENDING")
                    & or_(Debt.creditor_id == actor.id, Debt.debtor_id == actor.id)
                    & (Debt.created_by_id != actor.id),
                    (Debt.status == "DISPUTED") & (Debt.created_by_id == actor.id),
                )
            )
            .order_by(Debt.created_at)
        )
    )


@dataclass(frozen=True)
class Balance:
    owed_to_me: Decimal
    i_owe: Decimal

    @property
    def net(self) -> Decimal:
        return self.owed_to_me - self.i_owe


async def balance_summary(session: AsyncSession, actor: User) -> dict[str, Balance]:
    """Confirmed outstanding amounts per currency. Pending requests do not count."""
    totals: dict[str, list[Decimal]] = {}
    debts = await session.scalars(
        select(Debt).where(
            Debt.status == "ACTIVE", or_(Debt.creditor_id == actor.id, Debt.debtor_id == actor.id)
        )
    )
    for debt in debts:
        left = await outstanding_balance(session, debt)
        pair = totals.setdefault(debt.currency, [Decimal("0.00"), Decimal("0.00")])
        pair[0 if debt.creditor_id == actor.id else 1] += left
    return {currency: Balance(*pair) for currency, pair in sorted(totals.items())}


# --------------------------------------------------------------------------- payments


async def _sum_payments(session: AsyncSession, debt_id: int, status: str) -> Decimal:
    total = await session.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.debt_id == debt_id, Payment.status == status
        )
    )
    return Decimal(total or 0).quantize(Decimal("0.01"))


async def outstanding_balance(session: AsyncSession, debt: Debt) -> Decimal:
    paid = await _sum_payments(session, debt.id, "CONFIRMED")
    return max(Decimal("0.00"), debt.amount - paid)


async def create_payment(session: AsyncSession, actor: User, debt_id: int, amount: str | Decimal) -> Payment:
    """Either party records a repayment; the other one confirms it."""
    require_member(actor)
    amount = parse_amount(amount)
    debt = await _lock_debt(session, debt_id)
    if debt.status != "ACTIVE" or not _party(debt, actor):
        raise DomainError("To'lovni faqat faol qarz tomonlari yoza oladi.")
    balance = await outstanding_balance(session, debt)
    pending = await _sum_payments(session, debt.id, "PENDING")
    if amount > balance - pending:
        raise DomainError(
            f"To'lov qolgan summadan oshib ketdi. Tasdiq kutmagan qoldiq: "
            f"{format_money(balance - pending, debt.currency)}."
        )
    payment = Payment(
        debt_id=debt.id,
        payer_id=debt.debtor_id,
        receiver_id=debt.creditor_id,
        recorded_by_id=actor.id,
        amount=amount,
        currency=debt.currency,
    )
    session.add(payment)
    await session.flush()
    _audit(session, actor, "PAYMENT_PROPOSED", "payment", payment.id, f"amount={amount} {debt.currency}")
    return payment


async def decide_payment(session: AsyncSession, actor: User, payment_id: int, confirm: bool) -> Payment:
    require_member(actor)
    head = await session.get(Payment, payment_id)
    if head is None:
        raise DomainError("To'lov topilmadi.")
    debt = await _lock_debt(session, head.debt_id)  # lock order: debt, then payment
    payment = await session.scalar(
        select(Payment).where(Payment.id == payment_id).with_for_update().execution_options(populate_existing=True)
    )
    if payment.recorded_by_id == actor.id or payment.status != "PENDING" or not _party(debt, actor):
        raise DomainError("Bu to'lovni faqat ikkinchi tomon, u kutilayotganda hal qila oladi.")
    if debt.status != "ACTIVE":
        raise DomainError("Bu qarz endi faol emas.")
    payment.status = "CONFIRMED" if confirm else "REJECTED"
    if confirm:
        payment.confirmed_at = datetime.now(timezone.utc)
        if await outstanding_balance(session, debt) == 0:
            debt.status = "COMPLETED"
            debt.next_reminder_at = None
    _audit(
        session, actor, f"PAYMENT_{payment.status}", "payment", payment.id,
        f"amount={payment.amount} {payment.currency}; debt_id={debt.id}",
    )
    return payment


async def pending_payments_for(session: AsyncSession, actor: User, debt_id: int) -> list[Payment]:
    """Payments on this debt recorded by the other party, waiting for the actor."""
    return list(
        await session.scalars(
            select(Payment)
            .where(Payment.debt_id == debt_id, Payment.status == "PENDING", Payment.recorded_by_id != actor.id)
            .order_by(Payment.id)
        )
    )


# --------------------------------------------------------------------------- notifications


async def enqueue_notification(
    session: AsyncSession,
    recipient_id: int,
    text: str,
    dedupe_key: str,
    debt_id: int | None = None,
    keyboard_type: str | None = None,
    ref_id: int | None = None,
) -> None:
    session.add(
        Notification(
            recipient_id=recipient_id,
            debt_id=debt_id,
            ref_id=ref_id,
            text=text,
            dedupe_key=dedupe_key,
            keyboard_type=keyboard_type,
        )
    )


async def notify(
    session: AsyncSession,
    recipient_id: int,
    text: str,
    dedupe_key: str,
    debt_id: int | None = None,
    keyboard_type: str | None = None,
    ref_id: int | None = None,
) -> bool:
    """Queue a message for a member. People who have not joined yet are never messaged."""
    recipient = await session.get(User, recipient_id)
    if recipient is None or not recipient.is_member:
        return False
    await enqueue_notification(session, recipient_id, text, dedupe_key, debt_id, keyboard_type, ref_id)
    return True


async def request_repayment(session: AsyncSession, actor: User, debt_id: int, today: date) -> None:
    """Manual reminder from the creditor; at most one per debt per day."""
    require_member(actor)
    debt = await _lock_debt(session, debt_id)
    if debt.creditor_id != actor.id or debt.status != "ACTIVE":
        raise DomainError("Eslatmani faqat qarz bergan odam, faol qarz bo'yicha yubora oladi.")
    key = f"manual-reminder:{debt.id}:{today.isoformat()}"
    if await session.scalar(select(Notification.id).where(Notification.dedupe_key == key)):
        raise DomainError("Bugun bu qarz bo'yicha eslatma yuborilgan. Ertaga yana yuborish mumkin.")
    balance = await outstanding_balance(session, debt)
    name = await display_name(session, await session.get(User, debt.debtor_id), actor.id)
    await notify(
        session, debt.debtor_id,
        f"🔔 {name} qarzingizni qaytarishingizni so'ramoqda.\nQoldiq: {format_money(balance, debt.currency)}",
        key, debt.id, "open",
    )
    _audit(session, actor, "MANUAL_REMINDER", "debt", debt.id)


async def schedule_due_reminders(session: AsyncSession, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    debts = await session.scalars(
        select(Debt)
        .where(
            Debt.status == "ACTIVE",
            Debt.reminders_enabled.is_(True),
            Debt.next_reminder_at <= now,
        )
        .order_by(Debt.next_reminder_at)
        .limit(100)
        .with_for_update(skip_locked=True)
    )
    count = 0
    for debt in debts:
        balance = await outstanding_balance(session, debt)
        if balance <= 0:
            debt.status = "COMPLETED"
            debt.next_reminder_at = None
            continue
        debtor = await session.get(User, debt.debtor_id)
        due_at = debt.next_reminder_at or now
        debt.next_reminder_at = next_reminder_after(now)
        if debtor is None or not debtor.is_member or not debtor.reminders_enabled:
            continue
        creditor_name = await display_name(session, debtor, debt.creditor_id)
        await enqueue_notification(
            session,
            debtor.id,
            f"🔔 Eslatma: {creditor_name} oldidagi qarzingiz {format_money(balance, debt.currency)}.",
            f"reminder:{debt.id}:{due_at.isoformat()}",
            debt.id,
            "open",
        )
        count += 1
    return count
