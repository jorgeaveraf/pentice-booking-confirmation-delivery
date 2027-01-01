import pytest
from pydantic import ValidationError

from app.domain import (
    Ack,
    BookingInput,
    Bookings,
    Conflict,
    ContactInput,
    Envelope,
    Guest,
    LostAck,
)


@pytest.mark.parametrize("guest", ["+14155550123", "+442071838750"])
def test_sms_contact_requires_synthetic_e164(guest):
    contact = ContactInput(guest=guest, channel="SMS")
    assert contact.guest == guest


@pytest.mark.parametrize("guest", ["4155550123", "+0123456789", "+1 415 555 0123", "a@example.test"])
def test_sms_contact_rejects_non_e164(guest):
    with pytest.raises(ValidationError):
        ContactInput(guest=guest, channel="SMS")


async def test_contact_update_cas_preserves_delivery_and_code(tmp_path):
    bookings = Bookings(tmp_path / "bookings.jsonl")
    await bookings.open()
    original, created = await bookings.create(
        BookingInput(reservationId="R1", guest="a@example.test")
    )
    assert created and original["contactVersion"] == 1

    changed = await bookings.update_contact(
        "R1", "+14155550123", "SMS", expected_version=1
    )
    assert changed["guest"] == "+14155550123"
    assert changed["channel"] == "SMS"
    assert changed["contactVersion"] == 2
    assert changed["deliveryId"] == original["deliveryId"]
    assert changed["confirmationCode"] == original["confirmationCode"]
    assert changed["nextAttemptAt"] == 0

    # Same-target requests are harmless no-ops, including after a version moved.
    assert await bookings.update_contact("R1", "+14155550123", "SMS", 1) == changed
    with pytest.raises(Conflict, match="stale"):
        await bookings.update_contact("R1", "b@example.test", "EMAIL", 1)
    await bookings.store.close()


async def test_stale_ack_cannot_seal_new_contact(tmp_path):
    bookings = Bookings(tmp_path / "bookings.jsonl")
    await bookings.open()
    record, _ = await bookings.create(BookingInput(reservationId="R1", guest="a@example.test"))
    await bookings.update_contact("R1", "b@example.test", "EMAIL", 1)
    stale = Ack(deliveryId=record["deliveryId"], reservationId="R1", acknowledged=True)
    with pytest.raises(Conflict, match="stale"):
        await bookings.authorize(stale)
    current = stale.model_copy(update={"contactVersion": 2})
    sealed = await bookings.authorize(current)
    assert sealed["status"] == "FINALIZING"
    assert sealed["contactVersion"] == 2
    with pytest.raises(Conflict, match="sealed"):
        await bookings.update_contact("R1", "c@example.test", "EMAIL", 2)
    await bookings.store.close()


def envelope(version=1, guest="a@example.test", channel="EMAIL"):
    return Envelope(deliveryId="D1", reservationId="R1", guest=guest, channel=channel,
                    confirmationCode="AB123", contactVersion=version)


async def test_prepare_is_private_publish_once_and_lost_ack_survives_reopen(tmp_path):
    path = tmp_path / "guest.jsonl"
    guest = Guest(path)
    await guest.open()
    await guest.set_control({"dropNextAck": True})
    with pytest.raises(LostAck):
        await guest.prepare(envelope())
    assert guest.inbox == {}
    assert guest.staged["D1"]["contactVersion"] == 1
    await guest.store.close()

    recovered = Guest(path)
    await recovered.open()
    assert recovered.inbox == {}
    assert recovered.staged["D1"]["guest"] == "a@example.test"
    published = await recovered.publish(envelope())
    replay = await recovered.publish(envelope())
    assert published == replay
    assert len(recovered.inbox) == 1
    assert recovered.staged == {}
    await recovered.store.close()


async def test_newer_stage_replaces_old_and_only_current_can_publish(tmp_path):
    guest = Guest(tmp_path / "guest.jsonl")
    await guest.open()
    await guest.prepare(envelope())
    newer = envelope(2, "+14155550123", "SMS")
    ack = await guest.prepare(newer)
    assert ack.contactVersion == 2
    with pytest.raises(Conflict, match="current staged"):
        await guest.publish(envelope())
    assert guest.inbox == {}
    await guest.publish(newer)
    assert len(guest.inbox) == 1
    assert guest.inbox["D1"]["guest"] == "+14155550123"
    await guest.store.close()


async def test_finalizing_is_restored_in_pending_set_on_reopen(tmp_path):
    path = tmp_path / "bookings.jsonl"
    bookings = Bookings(path)
    await bookings.open()
    record, _ = await bookings.create(BookingInput(reservationId="R1", guest="a@example.test"))
    ack = Ack(deliveryId=record["deliveryId"], reservationId="R1", acknowledged=True)
    await bookings.authorize(ack)
    assert record["deliveryId"] in bookings.pending
    await bookings.store.close()

    recovered = Bookings(path)
    await recovered.open()
    assert recovered.records["R1"]["status"] == "FINALIZING"
    assert record["deliveryId"] in recovered.pending
    completed = await recovered.acknowledge(ack)
    assert completed["status"] == "ACKED"
    assert record["deliveryId"] not in recovered.pending
    await recovered.store.close()
