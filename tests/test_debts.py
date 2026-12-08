from decimal import Decimal

import pytest
from sqlalchemy import select

from qarzbot.models import AuditLog, Debt, DebtProposal, Payment
from qarzbot.services import (
    DomainError,
    awaiting_my_answer,
    balance_summary,
    cancel_debt,
    create_debt,
    create_payment,
    decide_correction,
    decide_debt,
    decide_payment,
    decide_proposal,
    forgive_debt,
    format_money,
    outstanding_balance,
    parse_amount,
    propose_amount,
    propose_correction,
)

from helpers import active_debt, pending_debt, pick, tx


# --- creating and answering requests -----------------------------------------


async def test_new_debt_is_pending_until_the_other_party_confirms(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob, "100000", currency="uzs")
    assert debt.status == "PENDING"
    assert (debt.creditor_id, debt.debtor_id) == (alice.id, bob.id)
    assert debt.currency == "UZS"
    assert debt.original_amount == Decimal("100000.00")
    async with session_factory() as session:
        assert await balance_summary(session, alice) == {}  # pending does not count
    confirmed = await tx(session_factory, decide_debt, bob, debt.id, "confirm")
    assert confirmed.status == "ACTIVE"
    assert confirmed.next_reminder_at is not None


async def test_borrower_can_record_a_debt_too(session_factory, alice, bob):
    debt = await pending_debt(session_factory, bob, alice, creator_is_creditor=False)
    assert (debt.creditor_id, debt.debtor_id) == (alice.id, bob.id)


async def test_debt_can_only_be_written_to_own_contacts(session_factory, alice, bob, carol):
    """A forged 'pick' button with someone else's user ID must not work."""
    with pytest.raises(DomainError):
        await tx(session_factory, create_debt, alice, carol.id, "100", "UZS", "", True)
    await pick(session_factory, bob, carol)  # Bob's contact, not Alice's
    with pytest.raises(DomainError):
        await tx(session_factory, create_debt, alice, carol.id, "100", "UZS", "", True)


async def test_creator_cannot_confirm_own_request(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob)
    with pytest.raises(DomainError):
        await tx(session_factory, decide_debt, alice, debt.id, "confirm")


async def test_outsider_cannot_confirm(session_factory, alice, bob, carol):
    debt = await pending_debt(session_factory, alice, bob)
    with pytest.raises(DomainError):
        await tx(session_factory, decide_debt, carol, debt.id, "confirm")


async def test_deactivated_party_cannot_confirm(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob)
    bob.is_active = False  # e.g. deactivated after receiving the request
    with pytest.raises(DomainError):
        await tx(session_factory, decide_debt, bob, debt.id, "confirm")


async def test_repeated_confirmation_is_rejected(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob)
    await tx(session_factory, decide_debt, bob, debt.id, "confirm")
    with pytest.raises(DomainError):
        await tx(session_factory, decide_debt, bob, debt.id, "confirm")
    with pytest.raises(DomainError):
        await tx(session_factory, decide_debt, bob, debt.id, "reject", "late")


@pytest.mark.parametrize("reason", [None, "", "  ", "no"])
async def test_rejection_requires_a_reason(session_factory, alice, bob, reason):
    debt = await pending_debt(session_factory, alice, bob)
    with pytest.raises(DomainError):
        await tx(session_factory, decide_debt, bob, debt.id, "reject", reason)
    async with session_factory() as session:
        assert (await session.get(Debt, debt.id)).status == "PENDING"


async def test_rejected_debt_keeps_reason_in_history(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob)
    rejected = await tx(session_factory, decide_debt, bob, debt.id, "reject", "Men 50 ming olganman")
    assert rejected.status == "REJECTED"
    assert rejected.decision_reason == "Men 50 ming olganman"
    async with session_factory() as session:
        log = await session.scalar(select(AuditLog).where(AuditLog.action == "DEBT_REJECTED"))
        assert "Men 50 ming olganman" in log.details


async def test_unknown_decision_is_rejected(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob)
    with pytest.raises(DomainError):
        await tx(session_factory, decide_debt, bob, debt.id, "approve-everything")


async def test_waiting_list(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob)
    async with session_factory() as session:
        assert [d.id for d in await awaiting_my_answer(session, bob)] == [debt.id]
        assert await awaiting_my_answer(session, alice) == []


# --- amounts and currencies ---------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [("100000", "100000.00"), ("100 000", "100000.00"), (" 99.5 ", "99.50"), ("1_000", "1000.00")],
)
def test_amount_formats(text, expected):
    assert parse_amount(text) == Decimal(expected)


@pytest.mark.parametrize("amount", ["0", "-5", "1.234", "abc", "NaN", "Infinity", "1e30", "100,000", "1,5", ""])
async def test_invalid_amounts_are_rejected(session_factory, alice, bob, amount):
    with pytest.raises(DomainError):
        await pending_debt(session_factory, alice, bob, amount)


@pytest.mark.parametrize("currency", ["", "US", "USDT", "12$", "сўм"])
async def test_invalid_currencies_are_rejected(session_factory, alice, bob, currency):
    with pytest.raises(DomainError):
        await pending_debt(session_factory, alice, bob, "1", currency=currency)


def test_format_money():
    assert format_money(Decimal("100000.00"), "UZS") == "100 000 so'm"
    assert format_money(Decimal("1250.50"), "USD") == "1 250.50 USD"


async def test_identical_open_debt_is_refused(session_factory, alice, bob):
    await pending_debt(session_factory, alice, bob, "100")
    with pytest.raises(DomainError):
        await pending_debt(session_factory, alice, bob, "100")


# --- cancelling ----------------------------------------------------------------


async def test_creator_can_cancel_an_unconfirmed_request(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob)
    with pytest.raises(DomainError):  # only the creator
        await tx(session_factory, cancel_debt, bob, debt.id)
    cancelled = await tx(session_factory, cancel_debt, alice, debt.id)
    assert cancelled.status == "CANCELLED"


async def test_cancelling_a_disputed_request_closes_the_counterproposal(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob, "500")
    await tx(session_factory, propose_amount, bob, debt.id, "400")
    await tx(session_factory, cancel_debt, alice, debt.id)
    async with session_factory() as session:
        assert (await session.scalar(select(DebtProposal))).status == "CANCELLED"


async def test_confirmed_debt_cannot_be_cancelled_by_anyone(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob)
    for actor in (alice, bob):
        with pytest.raises(DomainError):
            await tx(session_factory, cancel_debt, actor, debt.id)


# --- counterproposals ----------------------------------------------------------


async def test_counterproposal_accepted_keeps_full_history(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob, amount="500000")
    disputed = await tx(session_factory, propose_amount, bob, debt.id, Decimal("400000"))
    assert disputed.status == "DISPUTED"
    with pytest.raises(DomainError):  # only the original requester decides
        await tx(session_factory, decide_proposal, bob, debt.id, True)

    active = await tx(session_factory, decide_proposal, alice, debt.id, True)
    assert active.status == "ACTIVE"
    assert active.amount == Decimal("400000.00")
    assert active.original_amount == Decimal("500000.00")  # not lost

    async with session_factory() as session:
        proposal = await session.scalar(select(DebtProposal))
        assert (proposal.kind, proposal.status) == ("COUNTER", "ACCEPTED")
        assert proposal.previous_amount == Decimal("500000.00")
        assert proposal.proposed_amount == Decimal("400000.00")
        assert proposal.decided_by_id == alice.id
        log = await session.scalar(select(AuditLog).where(AuditLog.action == "DEBT_PROPOSAL_ACCEPTED"))
        assert log.details == "previous_amount=500000.00 UZS; proposed_amount=400000.00 UZS"


async def test_counterproposal_rejection_needs_a_reason(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob, amount="500000")
    await tx(session_factory, propose_amount, bob, debt.id, Decimal("400000"))
    with pytest.raises(DomainError):
        await tx(session_factory, decide_proposal, alice, debt.id, False)
    rejected = await tx(session_factory, decide_proposal, alice, debt.id, False, "Aniq 500 ming edi")
    assert rejected.status == "REJECTED"
    assert rejected.amount == Decimal("500000.00")
    async with session_factory() as session:
        proposal = await session.scalar(select(DebtProposal))
        assert (proposal.status, proposal.decision_reason) == ("REJECTED", "Aniq 500 ming edi")


async def test_creator_cannot_counterpropose_own_request(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob)
    with pytest.raises(DomainError):
        await tx(session_factory, propose_amount, alice, debt.id, Decimal("5"))


async def test_counterproposal_must_differ(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob, amount="100")
    with pytest.raises(DomainError):
        await tx(session_factory, propose_amount, bob, debt.id, Decimal("100"))


# --- forgiving -----------------------------------------------------------------


async def test_creditor_forgives_what_is_left(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "100")
    paid = await tx(session_factory, create_payment, bob, debt.id, "30")
    await tx(session_factory, decide_payment, alice, paid.id, True)
    waiting = await tx(session_factory, create_payment, bob, debt.id, "20")

    forgiven_debt, forgiven = await tx(session_factory, forgive_debt, alice, debt.id)
    assert forgiven == Decimal("70.00")
    assert forgiven_debt.status == "FORGIVEN"
    assert forgiven_debt.next_reminder_at is None
    async with session_factory() as session:
        assert (await session.get(Payment, waiting.id)).status == "CANCELLED"
        assert (await session.get(Payment, paid.id)).status == "CONFIRMED"  # history kept


async def test_only_the_creditor_can_forgive(session_factory, alice, bob, carol):
    debt = await active_debt(session_factory, alice, bob, "100")
    for actor in (bob, carol):
        with pytest.raises(DomainError):
            await tx(session_factory, forgive_debt, actor, debt.id)


async def test_pending_debt_cannot_be_forgiven(session_factory, alice, bob):
    debt = await pending_debt(session_factory, alice, bob)
    with pytest.raises(DomainError):
        await tx(session_factory, forgive_debt, alice, debt.id)


# --- corrections of an active debt ---------------------------------------------


async def test_correction_needs_the_other_party(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "500")
    proposal = await tx(session_factory, propose_correction, bob, debt.id, "450")
    async with session_factory() as session:
        stored = await session.get(Debt, debt.id)
        assert stored.amount == Decimal("500.00")  # unchanged until agreed
    with pytest.raises(DomainError):  # proposer cannot approve own correction
        await tx(session_factory, decide_correction, bob, proposal.id, True)

    accepted, updated = await tx(session_factory, decide_correction, alice, proposal.id, True)
    assert accepted.status == "ACCEPTED"
    assert updated.amount == Decimal("450.00")
    assert updated.original_amount == Decimal("500.00")


async def test_correction_rejection_needs_a_reason(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "500")
    proposal = await tx(session_factory, propose_correction, alice, debt.id, "600")
    with pytest.raises(DomainError):
        await tx(session_factory, decide_correction, bob, proposal.id, False, "")
    rejected, unchanged = await tx(session_factory, decide_correction, bob, proposal.id, False, "500 edi")
    assert rejected.decision_reason == "500 edi"
    assert unchanged.amount == Decimal("500.00")


async def test_only_one_correction_at_a_time(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "500")
    await tx(session_factory, propose_correction, alice, debt.id, "600")
    with pytest.raises(DomainError):
        await tx(session_factory, propose_correction, bob, debt.id, "450")


async def test_correction_cannot_go_below_payments(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "500")
    payment = await tx(session_factory, create_payment, bob, debt.id, "300")
    await tx(session_factory, decide_payment, alice, payment.id, True)
    await tx(session_factory, create_payment, bob, debt.id, "100")  # still pending
    with pytest.raises(DomainError):
        await tx(session_factory, propose_correction, alice, debt.id, "350")


async def test_correction_down_to_what_was_paid_completes_the_debt(session_factory, alice, bob):
    debt = await active_debt(session_factory, alice, bob, "500")
    payment = await tx(session_factory, create_payment, bob, debt.id, "300")
    await tx(session_factory, decide_payment, alice, payment.id, True)
    proposal = await tx(session_factory, propose_correction, bob, debt.id, "300")
    _, updated = await tx(session_factory, decide_correction, alice, proposal.id, True)
    assert updated.status == "COMPLETED"
    async with session_factory() as session:
        assert await outstanding_balance(session, updated) == 0


async def test_outsider_cannot_correct(session_factory, alice, bob, carol):
    debt = await active_debt(session_factory, alice, bob, "500")
    with pytest.raises(DomainError):
        await tx(session_factory, propose_correction, carol, debt.id, "1")
    proposal = await tx(session_factory, propose_correction, alice, debt.id, "400")
    with pytest.raises(DomainError):
        await tx(session_factory, decide_correction, carol, proposal.id, True)


# --- balance -----------------------------------------------------------------


async def test_balance_summary_per_currency(session_factory, alice, bob, carol):
    await active_debt(session_factory, alice, bob, "500000")   # Bob owes Alice
    await active_debt(session_factory, carol, alice, "200000")  # Alice owes Carol
    usd = await pending_debt(session_factory, alice, bob, "50", currency="USD")
    await tx(session_factory, decide_debt, bob, usd.id, "confirm")
    async with session_factory() as session:
        summary = await balance_summary(session, alice)
    assert summary["UZS"].owed_to_me == Decimal("500000.00")
    assert summary["UZS"].i_owe == Decimal("200000.00")
    assert summary["UZS"].net == Decimal("300000.00")
    assert summary["USD"].owed_to_me == Decimal("50.00")
