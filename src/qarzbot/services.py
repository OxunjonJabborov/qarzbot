from calendar import monthrange
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import random
import secrets

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from qarzbot.models import AuditLog, Debt, Invitation, Notification, Payment, User

REMINDER_INTERVALS = ("2d", "3d", "4d", "1w", "2w", "1m", "2m")


class DomainError(ValueError):
    pass


def parse_amount(value: str | Decimal) -> Decimal:
    try:
        raw_amount = Decimal(value)
    except (InvalidOperation, ValueError):
        raise DomainError("Amount must be a valid decimal number.") from None
    if raw_amount.is_finite() and raw_amount.as_tuple().exponent < -2:
        raise DomainError("Amounts may have no more than two decimal places.")
    try:
        amount = raw_amount.quantize(Decimal("0.01"))
    except InvalidOperation:
        raise DomainError("Amount must be within the supported range.") from None
    if not amount.is_finite() or amount <= 0 or amount > Decimal("9999999999999999.99"):
        raise DomainError("Amount must be greater than zero and within the supported range.")
    return amount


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


async def register_invitation(session: AsyncSession, actor: User, hours: int = 48) -> str:
    if hours <= 0:
        raise DomainError("Invitation lifetime must be positive.")
    token = secrets.token_urlsafe(32)
    invitation = Invitation(
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        created_by_id=actor.id,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=hours),
    )
    session.add(invitation)
    await session.flush()
    session.add(AuditLog(actor_id=actor.id, action="INVITATION_CREATED", entity_type="invitation", entity_id=invitation.id))
    return token


async def consume_invitation(
    session: AsyncSession, telegram_id: int, first_name: str, token: str
) -> User:
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    invitation = await session.scalar(
        select(Invitation).where(Invitation.token_hash == token_hash).with_for_update()
    )
    now = datetime.now(timezone.utc)
    if invitation is None or invitation.used_at is not None or invitation.expires_at <= now:
        raise DomainError("This invitation is invalid, expired, or already used.")
    existing = await session.scalar(select(User).where(User.telegram_id == telegram_id))
    if existing is not None:
        if not existing.is_active:
            raise DomainError("This account is not active.")
        invitation.used_at = now
        return existing
    user = User(telegram_id=telegram_id, first_name=first_name[:128])
    session.add(user)
    await session.flush()
    invitation.used_at = now
    session.add(AuditLog(actor_id=user.id, action="USER_REGISTERED", entity_type="user", entity_id=user.id))
    return user


async def create_debt(
    session: AsyncSession,
    actor: User,
    other_telegram_id: int,
    amount: Decimal,
    currency: str,
    description: str,
    actor_is_creditor: bool,
) -> Debt:
    amount = parse_amount(amount)
    currency = currency.strip().upper()
    if len(currency) != 3 or not currency.isascii() or not currency.isalpha():
        raise DomainError("Currency must be a three-letter code such as UZS.")
    if len(description) > 500:
        raise DomainError("Description must be at most 500 characters.")
    other = await session.scalar(
        select(User).where(User.telegram_id == other_telegram_id, User.is_active.is_(True))
    )
    if other is None or other.id == actor.id:
        raise DomainError("Choose another registered and active user.")
    await session.scalars(
        select(User.id)
        .where(User.id.in_((actor.id, other.id)))
        .order_by(User.id)
        .with_for_update()
    )
    creditor_id, debtor_id = (actor.id, other.id) if actor_is_creditor else (other.id, actor.id)
    duplicate = await session.scalar(
        select(Debt.id).where(
            Debt.creditor_id == creditor_id,
            Debt.debtor_id == debtor_id,
            Debt.amount == amount,
            Debt.currency == currency,
            Debt.status.in_(("PENDING", "ACTIVE", "DISPUTED")),
        )
    )
    if duplicate is not None:
        raise DomainError("A matching pending or active debt already exists.")
    debt = Debt(
        creditor_id=creditor_id,
        debtor_id=debtor_id,
        created_by_id=actor.id,
        amount=amount,
        currency=currency,
        description=description.strip(),
        status="PENDING",
    )
    session.add(debt)
    await session.flush()
    session.add(
        AuditLog(
            actor_id=actor.id,
            action="DEBT_CREATED",
            entity_type="debt",
            entity_id=debt.id,
            details=f"amount={debt.amount} {debt.currency}; creditor_id={creditor_id}; debtor_id={debtor_id}",
        )
    )
    return debt


async def decide_debt(session: AsyncSession, actor: User, debt_id: int, action: str) -> Debt:
    debt = await session.scalar(select(Debt).where(Debt.id == debt_id).with_for_update())
    if debt is None:
        raise DomainError("Debt not found.")
    if debt.status != "PENDING" or actor.id == debt.created_by_id or actor.id not in {
        debt.creditor_id, debt.debtor_id
    }:
        raise DomainError("Only the other party can decide this pending debt.")
    if action not in {"confirm", "reject"}:
        raise DomainError("Unknown debt decision.")
    debt.status = "ACTIVE" if action == "confirm" else "REJECTED"
    if debt.status == "ACTIVE":
        debt.next_reminder_at = datetime.now(timezone.utc) + timedelta(days=2)
    debt.updated_at = datetime.now(timezone.utc)
    session.add(
        AuditLog(
            actor_id=actor.id,
            action=f"DEBT_{debt.status}",
            entity_type="debt",
            entity_id=debt.id,
            details=f"amount={debt.amount} {debt.currency}",
        )
    )
    return debt


async def propose_amount(session: AsyncSession, actor: User, debt_id: int, amount: Decimal) -> Debt:
    amount = parse_amount(amount)
    debt = await session.scalar(select(Debt).where(Debt.id == debt_id).with_for_update())
    if debt is None or debt.status != "PENDING" or actor.id == debt.created_by_id or actor.id not in {
        debt.creditor_id, debt.debtor_id
    }:
        raise DomainError("Only the other party can propose an amount for a pending debt.")
    if amount == debt.amount:
        raise DomainError("The proposed amount must be different from the requested amount.")
    debt.proposed_amount = amount
    debt.proposed_by_id = actor.id
    debt.status = "DISPUTED"
    session.add(
        AuditLog(
            actor_id=actor.id,
            action="DEBT_AMOUNT_PROPOSED",
            entity_type="debt",
            entity_id=debt.id,
            details=f"proposed_amount={amount} {debt.currency}",
        )
    )
    return debt


async def decide_proposal(session: AsyncSession, actor: User, debt_id: int, accept: bool) -> Debt:
    debt = await session.scalar(select(Debt).where(Debt.id == debt_id).with_for_update())
    if debt is None or debt.status != "DISPUTED" or debt.created_by_id != actor.id:
        raise DomainError("Only the original requester can decide this counterproposal.")
    if accept:
        if debt.proposed_amount is None:
            raise DomainError("No counterproposal is available.")
        debt.amount = debt.proposed_amount
        debt.status = "ACTIVE"
        debt.next_reminder_at = datetime.now(timezone.utc) + timedelta(days=2)
    else:
        debt.status = "REJECTED"
    debt.proposed_amount = None
    debt.proposed_by_id = None
    debt.updated_at = datetime.now(timezone.utc)
    session.add(
        AuditLog(
            actor_id=actor.id,
            action="DEBT_PROPOSAL_ACCEPTED" if accept else "DEBT_PROPOSAL_REJECTED",
            entity_type="debt",
            entity_id=debt.id,
            details=f"original_amount={debt.amount} {debt.currency}; proposed_amount={debt.proposed_amount} {debt.currency}",
        )
    )
    return debt


async def outstanding_balance(session: AsyncSession, debt: Debt) -> Decimal:
    paid = await session.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.debt_id == debt.id, Payment.status == "CONFIRMED"
        )
    )
    return max(Decimal("0.00"), debt.amount - Decimal(paid or 0))


async def create_payment(session: AsyncSession, actor: User, debt_id: int, amount: Decimal) -> Payment:
    amount = parse_amount(amount)
    debt = await session.scalar(select(Debt).where(Debt.id == debt_id).with_for_update())
    if debt is None or debt.status != "ACTIVE" or actor.id not in {debt.creditor_id, debt.debtor_id}:
        raise DomainError("Only a party to an active debt can record a payment.")
    balance = await outstanding_balance(session, debt)
    pending = await session.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.debt_id == debt.id, Payment.status == "PENDING"
        )
    )
    if amount > balance - Decimal(pending or 0):
        raise DomainError("Payment exceeds the remaining unclaimed balance.")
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
    session.add(AuditLog(actor_id=actor.id, action="PAYMENT_PROPOSED", entity_type="payment", entity_id=payment.id))
    return payment


async def decide_payment(session: AsyncSession, actor: User, payment_id: int, confirm: bool) -> Payment:
    payment = await session.scalar(select(Payment).where(Payment.id == payment_id).with_for_update())
    if payment is None or payment.recorded_by_id == actor.id or payment.status != "PENDING":
        raise DomainError("Only the other party can decide this pending payment.")
    debt = await session.scalar(select(Debt).where(Debt.id == payment.debt_id).with_for_update())
    if debt is None or debt.status != "ACTIVE":
        raise DomainError("The associated debt is no longer active.")
    if actor.id not in {debt.creditor_id, debt.debtor_id}:
        raise DomainError("Only a party to the debt can decide the payment.")
    payment.status = "CONFIRMED" if confirm else "REJECTED"
    if confirm:
        payment.confirmed_at = datetime.now(timezone.utc)
        if await outstanding_balance(session, debt) == 0:
            debt.status = "COMPLETED"
            debt.next_reminder_at = None
    session.add(
        AuditLog(
            actor_id=actor.id,
            action=f"PAYMENT_{payment.status}",
            entity_type="payment",
            entity_id=payment.id,
            details=f"amount={payment.amount} {payment.currency}; debt_id={debt.id}",
        )
    )
    return payment


async def enqueue_notification(
    session: AsyncSession,
    recipient_id: int,
    text: str,
    dedupe_key: str,
    debt_id: int | None = None,
    keyboard_type: str | None = None,
) -> None:
    session.add(
        Notification(
            recipient_id=recipient_id,
            debt_id=debt_id,
            text=text,
            dedupe_key=dedupe_key,
            keyboard_type=keyboard_type,
        )
    )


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
        creditor = await session.get(User, debt.creditor_id)
        if debtor is None or creditor is None or not debtor.reminders_enabled:
            debt.next_reminder_at = add_calendar_interval(now, random.choice(REMINDER_INTERVALS))
            continue
        due_at = debt.next_reminder_at or now
        await enqueue_notification(
            session,
            debtor.id,
            f"Hello! {creditor.first_name} is requesting repayment of your outstanding debt "
            f"of {balance} {debt.currency}.",
            f"reminder:{debt.id}:{due_at.isoformat()}",
            debt.id,
        )
        debt.next_reminder_at = add_calendar_interval(now, random.choice(REMINDER_INTERVALS))
        count += 1
    return count
