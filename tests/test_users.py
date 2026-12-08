from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from qarzbot.models import Contact, Invitation, User
from qarzbot.services import (
    DomainError,
    cancel_debt,
    consume_invitation,
    display_name,
    notify,
    register_by_debt,
    register_invitation,
    remember_contact,
    rename_contact,
    require_member,
)

from helpers import pending_debt, pick, tx


async def test_invitation_registers_new_member(session_factory, alice):
    token = await tx(session_factory, register_invitation, alice)
    user = await tx(session_factory, consume_invitation, 6_000_000_000, "Dave", token)
    assert user.telegram_id == 6_000_000_000  # larger than a 32-bit integer
    assert user.is_member
    async with session_factory() as session:
        stored = await session.scalar(select(Invitation))
        assert stored.token_hash != token  # only the hash is stored
        assert stored.used_at is not None


async def test_invitation_is_single_use(session_factory, alice):
    token = await tx(session_factory, register_invitation, alice)
    await tx(session_factory, consume_invitation, 6_000_000_001, "Dave", token)
    with pytest.raises(DomainError):
        await tx(session_factory, consume_invitation, 6_000_000_002, "Eve", token)


async def test_expired_invitation_is_rejected(session_factory, alice):
    token = await tx(session_factory, register_invitation, alice)
    async with session_factory() as session, session.begin():
        invitation = await session.scalar(select(Invitation))
        invitation.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    with pytest.raises(DomainError):
        await tx(session_factory, consume_invitation, 6_000_000_003, "Dave", token)


async def test_unknown_token_is_rejected(session_factory):
    with pytest.raises(DomainError):
        await tx(session_factory, consume_invitation, 6_000_000_004, "Dave", "made-up-token")


async def test_deactivated_member_cannot_reuse_an_invitation(session_factory, alice, make_user):
    gone = await make_user("Gone", is_active=False)
    token = await tx(session_factory, register_invitation, alice)
    with pytest.raises(DomainError):
        await tx(session_factory, consume_invitation, gone.telegram_id, "Gone", token)


def test_require_member():
    with pytest.raises(DomainError):
        require_member(None)
    with pytest.raises(DomainError):
        require_member(User(telegram_id=1, first_name="x", is_active=False, registered_at=datetime.now(timezone.utc)))
    with pytest.raises(DomainError):
        require_member(User(telegram_id=1, first_name="x", is_active=True, registered_at=None))


# --- picking people and private names ---------------------------------------


async def test_picking_a_newcomer_creates_an_unregistered_placeholder(session_factory, alice):
    person = await tx(session_factory, remember_contact, alice, 7_000_000_001, "Shahriyor", None)
    assert person.registered_at is None
    assert not person.is_member  # cannot use the bot yet


async def test_alias_is_private_to_its_owner(session_factory, alice, bob, carol):
    await pick(session_factory, alice, bob, alias="Bobur aka")
    async with session_factory() as session:
        assert await display_name(session, alice, bob.id) == "Bobur aka"
        assert await display_name(session, carol, bob.id) == "Bob"  # Carol sees no alias


async def test_picking_again_keeps_the_saved_alias(session_factory, alice, bob):
    await pick(session_factory, alice, bob, alias="Bobur aka")
    await pick(session_factory, alice, bob)  # picked again from the contact list, no new name
    async with session_factory() as session:
        assert await display_name(session, alice, bob.id) == "Bobur aka"


async def test_rename_contact(session_factory, alice, bob):
    await pick(session_factory, alice, bob)
    await tx(session_factory, rename_contact, alice, bob.id, "  Bobur   ")
    async with session_factory() as session:
        assert await display_name(session, alice, bob.id) == "Bobur"
    with pytest.raises(DomainError):
        await tx(session_factory, rename_contact, alice, bob.id, "   ")


async def test_cannot_pick_self(session_factory, alice):
    with pytest.raises(DomainError):
        await tx(session_factory, remember_contact, alice, alice.telegram_id, "Me", None)


async def test_cannot_pick_a_deactivated_person(session_factory, alice, make_user):
    gone = await make_user("Gone", is_active=False)
    with pytest.raises(DomainError):
        await tx(session_factory, remember_contact, alice, gone.telegram_id, "Gone", None)


# --- joining through a debt -------------------------------------------------


async def test_newcomer_with_a_waiting_debt_is_registered_on_start(session_factory, alice, make_user):
    shahriyor = await make_user("Shahriyor", registered=False)
    await pending_debt(session_factory, alice, shahriyor, "100000")
    user = await tx(session_factory, register_by_debt, shahriyor.telegram_id, "Shahriyor T.")
    assert user is not None and user.is_member
    assert user.first_name == "Shahriyor T."


async def test_stranger_is_not_registered_on_start(session_factory):
    assert await tx(session_factory, register_by_debt, 7_000_000_099, "Stranger") is None


async def test_newcomer_whose_request_was_cancelled_is_not_registered(session_factory, alice, make_user):
    shahriyor = await make_user("Shahriyor", registered=False)
    debt = await pending_debt(session_factory, alice, shahriyor, "100000")
    await tx(session_factory, cancel_debt, alice, debt.id)
    assert await tx(session_factory, register_by_debt, shahriyor.telegram_id, "Shahriyor") is None


async def test_no_messages_are_queued_for_people_who_have_not_joined(session_factory, make_user):
    newcomer = await make_user("New", registered=False)
    assert await tx(session_factory, notify, newcomer.id, "hi", "k1") is False


async def test_contact_rows_are_per_owner(session_factory, alice, bob, carol):
    await pick(session_factory, alice, bob, alias="A's name")
    await pick(session_factory, carol, bob, alias="C's name")
    async with session_factory() as session:
        assert len(list(await session.scalars(select(Contact)))) == 2
