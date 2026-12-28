import asyncio

import pytest
from pydantic import ValidationError

from app import domain
from app.domain import (
    Ack,
    BookingInput,
    Bookings,
    BookingState,
    Conflict,
    Envelope,
    Guest,
    GuestState,
    LostAck,
    retry_delay,
)
from app.storage import JsonStore


def test_retry_backoff_caps_delay_not_attempts():
    assert [retry_delay(i, 1, 30) for i in (1, 2, 3, 6, 100000)] == [1, 2, 4, 30, 30]


@pytest.mark.parametrize("guest", ["bad", "", "a @b.test", 42])
def test_invalid_contact(guest):
    with pytest.raises(ValidationError):
        BookingInput(reservationId="R1", guest=guest)


def test_contact_normalization():
    assert (
        BookingInput(reservationId="R1", guest=" SYNTHETIC@EXAMPLE.TEST ").guest
        == "synthetic@example.test"
    )


async def test_collision_regenerates_without_overwrite(tmp_path, monkeypatch):
    store = JsonStore(
        tmp_path / "b.json", {"bookings": {}}, lambda s: BookingState.model_validate(s).model_dump()
    )
    await store.open()
    values = iter(["AAAAA", "AAAAA", "BBBBB"])
    monkeypatch.setattr(domain, "code_candidate", lambda: next(values))
    repo = Bookings(store)
    first, _ = await repo.create(BookingInput(reservationId="R1", guest="a@example.test"))
    second, _ = await repo.create(BookingInput(reservationId="R2", guest="a@example.test"))
    assert (first["confirmationCode"], second["confirmationCode"]) == ("AAAAA", "BBBBB")
    assert len((await store.read())["bookings"]) == 2


async def test_ack_idempotent_and_mismatch_rejected(api):
    app, client = api
    response = await client.post(
        "/bookings", json={"reservationId": "R1", "guest": "a@example.test"}
    )
    identity = response.json()["deliveryId"]
    ack = Ack(deliveryId=identity, reservationId="R1", acknowledged=True)
    first = await app.state.bookings.acknowledge(ack)
    second = await app.state.bookings.acknowledge(ack)
    assert first == second
    for invalid in [
        Ack(deliveryId="wrong", reservationId="R1", acknowledged=True),
        Ack(deliveryId=identity, reservationId="missing", acknowledged=True),
    ]:
        with pytest.raises(Conflict):
            await app.state.bookings.acknowledge(invalid)


async def test_guest_persists_before_losing_ack_and_reloads(tmp_path):
    def validate(s):
        return GuestState.model_validate(s).model_dump()

    store = JsonStore(tmp_path / "g.json", {"inbox": {}, "dropNextAck": True}, validate)
    await store.open()
    envelope = Envelope(
        deliveryId="D1", reservationId="R1", guest="a@example.test", confirmationCode="AB123"
    )
    with pytest.raises(LostAck):
        await Guest(store).receive(envelope)
    recovered = JsonStore(tmp_path / "g.json", {"inbox": {}}, validate)
    await recovered.open()
    ack = await Guest(recovered).receive(envelope)
    assert ack.acknowledged
    assert len((await recovered.read())["inbox"]) == 1
    with pytest.raises(Conflict):
        await Guest(recovered).receive(envelope.model_copy(update={"confirmationCode": "ZZ999"}))


async def test_write_failure_leaves_previous_snapshot(tmp_path, monkeypatch):
    store = JsonStore(tmp_path / "x.json", {"value": 1}, lambda s: s)
    await store.open()
    before = store.path.read_bytes()

    def fail(*args):
        raise OSError("injected pre-replace failure")

    monkeypatch.setattr("app.storage.os.replace", fail)
    with pytest.raises(OSError):
        await store.change(lambda s: s.update(value=2))
    assert store.path.read_bytes() == before
    assert not list(tmp_path.glob(".x.json.*"))


async def test_disk_write_is_off_event_loop(tmp_path, monkeypatch):
    store = JsonStore(tmp_path / "x.json", {"value": 0}, lambda s: s)
    await store.open()
    import threading

    original = store._write
    main_thread = threading.get_ident()
    seen = []

    def check(state):
        seen.append(threading.get_ident())
        original(state)

    monkeypatch.setattr(store, "_write", check)
    await store.change(lambda s: s.update(value=1))
    assert seen and seen[0] != main_thread


async def test_concurrent_store_updates_are_not_lost(tmp_path):
    store = JsonStore(tmp_path / "x.json", {"value": 0}, lambda s: s)
    await store.open()
    await asyncio.gather(
        *(store.change(lambda s: s.update(value=s["value"] + 1)) for _ in range(25))
    )
    assert (await store.read())["value"] == 25


async def test_cancelled_write_completes_before_lock_is_released(tmp_path, monkeypatch):
    import threading

    store = JsonStore(tmp_path / "x.json", {"value": 0}, lambda s: s)
    await store.open()
    entered, release = threading.Event(), threading.Event()
    original = store._write

    def slow(state):
        entered.set()
        release.wait(timeout=3)
        original(state)

    monkeypatch.setattr(store, "_write", slow)
    writing = asyncio.create_task(store.change(lambda s: s.update(value=1)))
    await asyncio.to_thread(entered.wait, 2)
    writing.cancel()
    reading = asyncio.create_task(store.read())
    await asyncio.sleep(0.02)
    assert not reading.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await writing
    assert (await reading)["value"] == 1
    assert __import__("json").loads(store.path.read_text())["value"] == 1


async def test_uncertain_write_failure_fails_closed(tmp_path, monkeypatch):
    store = JsonStore(tmp_path / "x.json", {"value": 0}, lambda s: s)
    await store.open()
    original = store._write

    def fail_after_commit(state):
        original(state)
        raise OSError("directory sync failed after replacement")

    monkeypatch.setattr(store, "_write", fail_after_commit)
    with pytest.raises(OSError):
        await store.change(lambda s: s.update(value=1))
    with pytest.raises(OSError):
        await store.read()
    with pytest.raises(OSError):
        await store.change(lambda s: s.update(value=2))
    recovered = JsonStore(store.path, {}, lambda s: s)
    await recovered.open()
    assert (await recovered.read())["value"] == 1
