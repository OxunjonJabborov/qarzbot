import asyncio
from decimal import Decimal

import pytest

from qarzbot.services import DomainError, create_payment, decide_payment, outstanding_balance

from conftest import requires_postgres
from helpers import active_debt, pending_debt, tx


async def balance_of(session_factory, debt):
    async with session_factory() as session:
        return await outstanding_balance(session, debt)


async def test_partial_then_full_repayment(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "500000")

    p1 = await tx(session_factory, create_payment, bob, debt.id, "200000")
    assert await balance_of(session_factory, debt) == Decimal("500000.00")  # not yet confirmed
    await tx(session_factory, decide_payment, alice, p1.id, True)
    assert await balance_of(session_factory, debt) == Decimal("300000.00")

    p2 = await tx(session_factory, create_payment, bob, debt.id, "100000")
    await tx(session_factory, decide_payment, alice, p2.id, True)
    assert await balance_of(session_factory, debt) == Decimal("200000.00")

    p3 = await tx(session_factory, create_payment, alice, debt.id, "200000")  # creditor records it
    await tx(session_factory, decide_payment, bob, p3.id, True)  # so the debtor confirms
    async with session_factory() as session:
        from qarzbot.models import Debt

        refreshed = await session.get(Debt, debt.id)
        assert refreshed.status == "COMPLETED"
        assert refreshed.next_reminder_at is None


async def test_excessive_payment_is_rejected(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "100")
    with pytest.raises(DomainError):
        await tx(session_factory, create_payment, bob, debt.id, "100.01")


async def test_pending_payments_count_against_the_balance(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "100")
    await tx(session_factory, create_payment, bob, debt.id, "60")
    with pytest.raises(DomainError):
        await tx(session_factory, create_payment, bob, debt.id, "41")


async def test_rejected_payment_frees_the_balance(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "100")
    payment = await tx(session_factory, create_payment, bob, debt.id, "100")
    rejected = await tx(session_factory, decide_payment, alice, payment.id, False)
    assert rejected.status == "REJECTED"
    assert await balance_of(session_factory, debt) == Decimal("100.00")
    await tx(session_factory, create_payment, bob, debt.id, "100")


async def test_payment_confirmation_is_idempotent(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "100")
    payment = await tx(session_factory, create_payment, bob, debt.id, "30")
    await tx(session_factory, decide_payment, alice, payment.id, True)
    with pytest.raises(DomainError):
        await tx(session_factory, decide_payment, alice, payment.id, True)
    assert await balance_of(session_factory, debt) == Decimal("70.00")


async def test_recorder_cannot_confirm_own_payment(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "100")
    payment = await tx(session_factory, create_payment, bob, debt.id, "30")
    with pytest.raises(DomainError):
        await tx(session_factory, decide_payment, bob, payment.id, True)


async def test_outsider_cannot_record_or_confirm(session_factory, alice, bob, carol):
    debt = await active_debt(session_factory, alice, bob, "100")
    with pytest.raises(DomainError):
        await tx(session_factory, create_payment, carol, debt.id, "10")
    payment = await tx(session_factory, create_payment, bob, debt.id, "10")
    with pytest.raises(DomainError):
        await tx(session_factory, decide_payment, carol, payment.id, True)


async def test_no_payments_on_pending_debt(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob, "100")
    with pytest.raises(DomainError):
        await tx(session_factory, create_payment, bob, debt.id, "10")


@pytest.mark.parametrize("amount", ["abc", "0", "-1", "1.001"])
async def test_invalid_payment_amounts(session_factory, alice, bob, amount):
    debt = await active_debt(session_factory, alice, bob, "100")
    with pytest.raises(DomainError):
        await tx(session_factory, create_payment, bob, debt.id, amount)


@requires_postgres
async def test_concurrent_payments_cannot_exceed_balance(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "100")
    results = await asyncio.gather(
        *(tx(session_factory, create_payment, bob, debt.id, "60") for _ in range(5)),
        return_exceptions=True,
    )
    created = [r for r in results if not isinstance(r, Exception)]
    assert len(created) == 1
    assert all(isinstance(r, DomainError) for r in results if isinstance(r, Exception))
