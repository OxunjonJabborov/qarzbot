from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator


class Base(DeclarativeBase):
    pass


DEBT_STATUSES = ("PENDING", "DISPUTED", "ACTIVE", "REJECTED", "CANCELLED", "COMPLETED", "FORGIVEN")
PAYMENT_STATUSES = ("PENDING", "CONFIRMED", "REJECTED", "CANCELLED")
PROPOSAL_STATUSES = ("PENDING", "ACCEPTED", "REJECTED", "CANCELLED")
# COUNTER: the other party disagrees with a new request's amount.
# CORRECTION: either party asks to change the amount of an already active debt.
PROPOSAL_KINDS = ("COUNTER", "CORRECTION")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware UTC datetime on every backend.

    PostgreSQL keeps the offset; SQLite (used in tests) returns naive values,
    which would break comparisons with aware datetimes.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Naive datetimes are not allowed; use timezone-aware UTC values.")
        return value.astimezone(timezone.utc)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    first_name: Mapped[str] = mapped_column(String(128))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    # NULL = picked as a debt counterparty but has not pressed /start yet.
    # Such a person cannot use the bot and is never messaged until registered.
    registered_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    @property
    def is_member(self) -> bool:
        return self.is_active and self.registered_at is not None


class Contact(Base):
    """A member's private name for another person. Visible only to its owner."""

    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("owner_id", "user_id", name="uq_contacts_owner_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    alias: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Invitation(Base):
    __tablename__ = "invitations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Debt(Base):
    __tablename__ = "debts"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_debts_amount_positive"),
        CheckConstraint("original_amount > 0", name="ck_debts_original_amount_positive"),
        CheckConstraint("creditor_id <> debtor_id", name="ck_debts_distinct_parties"),
        CheckConstraint("proposed_amount IS NULL OR proposed_amount > 0", name="ck_debts_proposed_amount_positive"),
        CheckConstraint(_in("status", DEBT_STATUSES), name="ck_debts_status"),
        Index("ix_debts_parties_status", "creditor_id", "debtor_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    creditor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    debtor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    # Amount as first requested; never changed, so a counterproposal cannot erase it.
    original_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3))
    description: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True)
    proposed_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    proposed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # Why the debt was rejected (required by the business rules).
    decision_reason: Mapped[str | None] = mapped_column(String(500))
    reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    next_reminder_at: Mapped[datetime | None] = mapped_column(UTCDateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    payments: Mapped[list["Payment"]] = relationship(back_populates="debt")
    proposals: Mapped[list["DebtProposal"]] = relationship(back_populates="debt")


class DebtProposal(Base):
    """History of amount proposals for a debt: counterproposals and corrections."""

    __tablename__ = "debt_proposals"
    __table_args__ = (
        CheckConstraint("previous_amount > 0", name="ck_debt_proposals_previous_positive"),
        CheckConstraint("proposed_amount > 0", name="ck_debt_proposals_proposed_positive"),
        CheckConstraint(_in("status", PROPOSAL_STATUSES), name="ck_debt_proposals_status"),
        CheckConstraint(_in("kind", PROPOSAL_KINDS), name="ck_debt_proposals_kind"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    debt_id: Mapped[int] = mapped_column(ForeignKey("debts.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16), default="COUNTER")
    proposed_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    previous_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    proposed_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    decision_reason: Mapped[str | None] = mapped_column(String(500))

    debt: Mapped[Debt] = relationship(back_populates="proposals")


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_payments_amount_positive"),
        CheckConstraint(_in("status", PAYMENT_STATUSES), name="ck_payments_status"),
        Index("ix_payments_debt_status", "debt_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    debt_id: Mapped[int] = mapped_column(ForeignKey("debts.id"), index=True)
    payer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    receiver_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    recorded_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    debt: Mapped[Debt] = relationship(back_populates="payments")


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("dedupe_key", name="uq_notifications_dedupe_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    recipient_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    debt_id: Mapped[int | None] = mapped_column(ForeignKey("debts.id"), index=True)
    # ID used by the inline keyboard (payment or proposal ID); avoids parsing dedupe_key.
    ref_id: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    keyboard_type: Mapped[str | None] = mapped_column(String(16))
    dedupe_key: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_attempt_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[int] = mapped_column(Integer)
    details: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
