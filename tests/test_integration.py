import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.main import create_app

PAYLOAD = {"reservationId": "R1", "guest": "guest@example.test"}


async def test_creation_lookup_no_code_leak(api):
    app, client = api
    response = await client.post("/bookings", json=PAYLOAD)
    assert response.status_code == 201
    assert set(response.json()) == {"reservationId", "deliveryId", "status"}
    assert "location" not in response.headers
    record = app.state.bookings.records["R1"]
    code = record["confirmationCode"]
    assert len(code) == 5 and code.isalnum()
    assert code not in response.text and code not in str(response.headers)
    resolved = await client.get("/" + code)
    assert resolved.status_code == 200
    assert resolved.json()["reservationId"] == "R1"
    assert (await client.get("/XXXXX")).status_code == 404 or code == "XXXXX"
    state = (await client.get("/demo/state")).json()
    assert "confirmationCode" not in state["bookings"][0]


async def test_concurrent_duplicates_and_conflict(api):
    app, client = api
    responses = await asyncio.gather(*(client.post("/bookings", json=PAYLOAD) for _ in range(20)))
    assert sum(r.status_code == 201 for r in responses) == 1
    assert all(r.status_code in (200, 201) for r in responses)
    assert len({r.json()["deliveryId"] for r in responses}) == 1
    assert len(app.state.bookings.records) == 1
    conflict = await client.post("/bookings", json={**PAYLOAD, "guest": "other@example.test"})
    assert conflict.status_code == 409
    normalized = await client.post("/bookings", json={**PAYLOAD, "guest": " GUEST@EXAMPLE.TEST "})
    assert normalized.status_code == 200


async def test_offline_lost_ack_then_deduplicated_success(api):
    app, client = api
    await client.patch("/demo/guest", json={"online": False})
    result = await client.post("/bookings", json=PAYLOAD)
    identity = result.json()["deliveryId"]
    for _ in range(7):
        await app.state.dispatcher.deliver_once(identity)
    state = (await client.get("/demo/state")).json()
    assert state["bookings"][0]["attempts"] == 0
    assert state["delivery"]["paused"] is True
    assert state["bookings"][0]["status"] == "PENDING"
    assert not state["guest"]["inbox"]
    await client.patch("/demo/guest", json={"online": True, "dropNextAck": True})
    await app.state.dispatcher.deliver_once(identity)
    state = (await client.get("/demo/state")).json()
    # A lost preparation ACK leaves no guest-visible effect. The contact may
    # still change before the sender durably seals the matching revision.
    assert len(state["guest"]["inbox"]) == 0
    assert state["guest"]["prepared"] == 1
    assert state["bookings"][0]["status"] == "PENDING"
    await app.state.dispatcher.deliver_once(identity)
    state = (await client.get("/demo/state")).json()
    assert len(state["guest"]["inbox"]) == 1
    assert state["bookings"][0]["status"] == "ACKED"
    assert state["bookings"][0]["attempts"] == 2
    await app.state.dispatcher.deliver_once(identity)
    assert (await app.state.bookings.get(identity))["attempts"] == 2


@pytest.mark.parametrize(
    "reply",
    [
        {"acknowledged": True, "deliveryId": "wrong", "reservationId": "R1"},
        {"acknowledged": False, "deliveryId": "wrong", "reservationId": "R1"},
        {},
    ],
)
async def test_invalid_ack_does_not_mark_delivered(api, reply):
    app, client = api
    result = await client.post("/bookings", json=PAYLOAD)
    identity = result.json()["deliveryId"]
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json=reply)),
        base_url="http://test",
    ) as fake:
        app.state.dispatcher.client = fake
        await app.state.dispatcher.deliver_once(identity)
    assert (await app.state.bookings.get(identity))["status"] == "PENDING"


async def test_storage_failure_no_acceptance_no_delivery(api, monkeypatch):
    app, client = api

    def fail(state):
        raise OSError("simulated full disk")

    monkeypatch.setattr(app.state.bookings.store, "_append_batch", fail)
    response = await client.post("/bookings", json=PAYLOAD)
    assert response.status_code == 503
    assert not app.state.guest.inbox
    assert app.state.dispatcher.queue.empty()


async def test_restart_recovers_pending_and_guest_dedup(tmp_path):
    identity = None
    for stage in range(3):
        app = create_app(tmp_path, start_worker=False)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                app.state.dispatcher.client = client
                if stage == 0:
                    await client.patch("/demo/guest", json={"online": False})
                    identity = (await client.post("/bookings", json=PAYLOAD)).json()["deliveryId"]
                    await app.state.dispatcher.deliver_once(identity)
                elif stage == 1:
                    assert (await app.state.bookings.get(identity))["status"] == "PENDING"
                    await client.patch("/demo/guest", json={"online": True, "dropNextAck": True})
                    await app.state.dispatcher.deliver_once(identity)
                else:
                    await app.state.dispatcher.deliver_once(identity)
                    state = (await client.get("/demo/state")).json()
                    assert len(state["guest"]["inbox"]) == 1
                    assert state["bookings"][0]["status"] == "ACKED"


async def test_dispatcher_recovers_queue_and_new_booking_not_blocked(tmp_path):
    app = create_app(tmp_path, start_worker=False)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            await client.patch("/demo/guest", json={"online": False})
            await client.post("/bookings", json=PAYLOAD)
    recovered = create_app(tmp_path, start_worker=False, retry_base=0.01, retry_cap=0.02)
    async with recovered.router.lifespan_context(recovered):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=recovered), base_url="http://test"
        ) as client:
            recovered.state.dispatcher.client = client
            await recovered.state.dispatcher.start()
            try:
                await asyncio.sleep(0.08)
                state = (await client.get("/demo/state")).json()
                assert state["bookings"][0]["attempts"] == 0
                assert state["delivery"]["parked"] == 1
                await client.patch("/demo/guest", json={"online": True})
                await client.post("/bookings", json={**PAYLOAD, "reservationId": "R2"})
                for _ in range(50):
                    state = (await client.get("/demo/state")).json()
                    if all(b["status"] == "ACKED" for b in state["bookings"]):
                        break
                    await asyncio.sleep(0.01)
                assert len(state["guest"]["inbox"]) == 2
                assert all(b["status"] == "ACKED" for b in state["bookings"])
            finally:
                await recovered.state.dispatcher.close()


@pytest.mark.parametrize(
    "corruption", ["{broken", json.dumps({"version": 1, "bookings": {"R1": {}}})]
)
async def test_corrupt_storage_fails_closed(tmp_path, corruption):
    (tmp_path / "bookings.json").write_text(corruption)
    (tmp_path / "guest.json").write_text('{"inbox":{}}')
    app = create_app(tmp_path)
    with pytest.raises((ValueError, ValidationError)):
        async with app.router.lifespan_context(app):
            pytest.fail("Must not start with corrupt inventory")


async def test_second_owner_rejected(tmp_path):
    first = create_app(tmp_path, start_worker=False)
    second = create_app(tmp_path, start_worker=False)
    async with first.router.lifespan_context(first):
        with pytest.raises(BlockingIOError):
            async with second.router.lifespan_context(second):
                pytest.fail("Two owners would corrupt file state")


async def test_input_contracts(api):
    _, client = api
    for payload in [
        {},
        {**PAYLOAD, "callback": "http://external.test"},
        {**PAYLOAD, "reservationId": "../bad"},
    ]:
        assert (await client.post("/bookings", json=payload)).status_code == 422
    assert (await client.patch("/demo/guest", json={"online": "false"})).status_code == 422


async def test_missing_snapshot_fails_closed(tmp_path):
    (tmp_path / "bookings.json").write_text('{"bookings":{}}')
    app = create_app(tmp_path)
    with pytest.raises(RuntimeError, match="Incomplete snapshot pair"):
        async with app.router.lifespan_context(app):
            pytest.fail("Missing receiver state must not silently reset deduplication")


async def test_cancelled_caller_cannot_leave_committed_delivery_unscheduled(api, monkeypatch):
    import threading

    app, client = api
    entered, release = threading.Event(), threading.Event()
    store = app.state.bookings.store
    original = store._append_batch

    def slow(snapshot):
        entered.set()
        release.wait(timeout=3)
        original(snapshot)

    monkeypatch.setattr(store, "_append_batch", slow)
    request = asyncio.create_task(client.post("/bookings", json=PAYLOAD))
    await asyncio.to_thread(entered.wait, 2)
    request.cancel()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await request
    persisted = app.state.bookings.records["R1"]
    _, scheduled_id = app.state.dispatcher.queue.get_nowait()
    assert scheduled_id == persisted["deliveryId"]


async def test_legacy_snapshot_migration_preserves_code_and_inbox(tmp_path):
    from app.domain import BookingRecord, InboxItem
    from app.domain import now as timestamp

    booking = BookingRecord(
        **PAYLOAD, confirmationCode="ABC12", deliveryId="D-legacy", createdAt=timestamp()
    ).model_dump()
    received = InboxItem(
        **{k: booking[k] for k in ("reservationId", "guest", "confirmationCode", "deliveryId")},
        receivedAt=timestamp(),
    ).model_dump()
    old_bookings = json.dumps({"bookings": {"R1": booking}})
    old_guest = json.dumps({"inbox": {"D-legacy": received}, "online": False})
    (tmp_path / "bookings.json").write_text(old_bookings)
    (tmp_path / "guest.json").write_text(old_guest)
    for _ in range(2):
        app = create_app(tmp_path, start_worker=False)
        async with app.router.lifespan_context(app):
            assert app.state.bookings.lookup("ABC12")["deliveryId"] == "D-legacy"
            assert len(app.state.guest.inbox) == 1
            assert not app.state.guest.online
    assert (tmp_path / "bookings.json").read_text() == old_bookings
    assert (tmp_path / "guest.json").read_text() == old_guest
    assert not (tmp_path / ".migration-pending").exists()


async def test_demo_pagination_and_summary_do_not_dump_whole_inventory(api):
    app, client = api
    await asyncio.gather(
        *(client.post("/bookings", json={**PAYLOAD, "reservationId": f"R-{n}"}) for n in range(120))
    )
    response = await client.get("/demo/state?limit=10")
    state = response.json()
    assert len(state["bookings"]) == 10
    assert state["totals"]["bookings"] == 120
    assert state["totals"]["pending"] == 120
    assert state["pagination"]["nextOffset"] == 10
    second = (await client.get("/demo/state?limit=10&offset=10")).json()
    assert not {b["reservationId"] for b in state["bookings"]} & {
        b["reservationId"] for b in second["bookings"]
    }
    focused = (await client.get("/demo/state?reservationId=R-0")).json()
    assert len(focused["bookings"]) == 1 and focused["bookings"][0]["reservationId"] == "R-0"
    assert (await client.get("/demo/state?limit=1001")).status_code == 422


async def test_concurrent_code_reservations_stay_unique_before_group_commit(api, monkeypatch):
    import itertools

    from app import domain

    app, client = api
    counter = itertools.count()

    def candidate():
        number = next(counter)
        return "AAAAA" if number < 2 else f"{number:05d}"

    monkeypatch.setattr(domain, "code_candidate", candidate)
    replies = await asyncio.gather(
        *(
            client.post("/bookings", json={**PAYLOAD, "reservationId": f"COLLISION-{n}"})
            for n in range(20)
        )
    )
    assert all(reply.status_code == 201 for reply in replies)
    codes = [booking["confirmationCode"] for booking in app.state.bookings.records.values()]
    assert len(codes) == len(set(codes)) == 20


async def test_known_offline_parks_without_requests_or_attempt_writes_and_wakes(api):
    app, client = api
    calls = []

    async def observed(request):
        calls.append(request)
        return httpx.Response(503)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(observed), base_url="http://guest"
    ) as fake:
        app.state.dispatcher.client = fake
        await client.patch("/demo/guest", json={"online": False})
        response = await client.post("/bookings", json=PAYLOAD)
        identity = response.json()["deliveryId"]
        size = app.state.bookings.store.path.stat().st_size
        await app.state.dispatcher.start()
        try:
            await asyncio.sleep(0.08)
            assert not calls
            assert (await app.state.bookings.get(identity))["attempts"] == 0
            assert app.state.bookings.store.path.stat().st_size == size
            assert identity in app.state.dispatcher.parked
            app.state.dispatcher.client = client
            await client.patch("/demo/guest", json={"online": True})
            for _ in range(50):
                if (await app.state.bookings.get(identity))["status"] == "ACKED":
                    break
                await asyncio.sleep(0.01)
            record = await app.state.bookings.get(identity)
            assert record["status"] == "ACKED" and record["attempts"] == 1
            assert len(app.state.guest.inbox) == 1
        finally:
            await app.state.dispatcher.close()


async def test_offline_restart_fallback_recheck_recovers_missed_notification(tmp_path):
    first = create_app(tmp_path, start_worker=False)
    async with first.router.lifespan_context(first):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=first), base_url="http://test"
        ) as client:
            await client.patch("/demo/guest", json={"online": False})
            identity = (await client.post("/bookings", json=PAYLOAD)).json()["deliveryId"]
    app = create_app(tmp_path, start_worker=False, retry_base=0.01, retry_cap=0.02)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            app.state.dispatcher.client = client
            await app.state.dispatcher.start()
            try:
                await asyncio.sleep(0.06)
                assert (await app.state.bookings.get(identity))["attempts"] == 0
                # Deliberately bypass the route notification: shared periodic check must recover.
                await app.state.guest.set_control({"online": True})
                for _ in range(60):
                    if (await app.state.bookings.get(identity))["status"] == "ACKED":
                        break
                    await asyncio.sleep(0.01)
                assert (await app.state.bookings.get(identity))["status"] == "ACKED"
            finally:
                await app.state.dispatcher.close()


async def test_unknown_transport_failure_still_retries_without_ack(api):
    app, client = api
    response = await client.post("/bookings", json=PAYLOAD)
    identity = response.json()["deliveryId"]
    app.state.dispatcher.base = 0.01
    app.state.dispatcher.cap = 0.02
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(503)), base_url="http://guest"
    ) as fake:
        app.state.dispatcher.client = fake
        await app.state.dispatcher.start()
        try:
            await asyncio.sleep(0.12)
            record = await app.state.bookings.get(identity)
            assert record["attempts"] >= 3 and record["status"] == "PENDING"
            assert not app.state.dispatcher.parked
        finally:
            await app.state.dispatcher.close()


async def test_ui_document_and_assets_bypass_legacy_cache(api):
    import re

    _, client = api
    response = await client.get("/")
    assert response.headers["cache-control"] == "no-store"
    css = re.search(r'href="(/static/style.css\?v=([a-f0-9]{20}))"', response.text)
    js = re.search(r'src="(/static/app.js\?v=([a-f0-9]{20}))"', response.text)
    assert css and js and css[2] == js[2]
    for path in (css[1], js[1], "/static/assets/pentice-mark.png"):
        asset = await client.get(path)
        assert asset.status_code == 200
        assert asset.headers["cache-control"] == "no-store"


async def test_ui_revision_changes_with_content_not_filename(monkeypatch, tmp_path):
    from app import main

    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text('<link href="/static/style.css"><script src="/static/app.js"></script>')
    (static / "style.css").write_text("body{color:black}")
    (static / "app.js").write_text("// first revision")
    monkeypatch.setattr(main, "STATIC", static)

    async def document():
        app = main.create_app(data_dir=tmp_path / "data", start_worker=False)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return (await client.get("/")).text

    first = await document()
    assert first == await document()
    (static / "style.css").write_text("body{color:white}")
    second = await document()
    assert first != second
    (static / "app.js").write_text("// next revision")
    assert second != await document()


async def test_demo_receipt_join_matches_booking_page_despite_receive_order(api):
    app, client = api
    first = (await client.post("/bookings", json={"reservationId": "JOIN-A", "guest": "a@example.test"})).json()
    second = (await client.post("/bookings", json={"reservationId": "JOIN-B", "guest": "b@example.test"})).json()
    await app.state.dispatcher.deliver_once(second["deliveryId"])
    await app.state.dispatcher.deliver_once(first["deliveryId"])
    default = (await client.get("/demo/state?limit=1")).json()
    assert default["bookings"][0]["reservationId"] == "JOIN-B"
    assert default["guest"]["inbox"][0]["reservationId"] == "JOIN-A"
    joined = (await client.get("/demo/state?limit=1&matchReceipts=true")).json()
    assert joined["guest"]["inbox"][0]["reservationId"] == "JOIN-B"
    assert "confirmationCode" not in joined["bookings"][0]
    assert len(joined["bookings"]) == len(joined["guest"]["inbox"]) == 1


async def test_demo_receipt_join_never_exposes_unreceived_sender_code(api):
    app, client = api
    created = await client.post("/bookings", json={"reservationId": "JOIN-PENDING", "guest": "pending@example.test"})
    joined = (await client.get("/demo/state?matchReceipts=true")).json()
    assert joined["guest"]["inbox"] == []
    assert "confirmationCode" not in joined["bookings"][0]
    assert app.state.bookings.records["JOIN-PENDING"]["confirmationCode"] not in created.text
    await app.state.dispatcher.deliver_once(created.json()["deliveryId"])
    received = (await client.get("/demo/state?matchReceipts=true")).json()
    assert len(received["guest"]["inbox"]) == 1
    assert received["guest"]["inbox"][0]["confirmationCode"] == app.state.guest.inbox[created.json()["deliveryId"]]["confirmationCode"]
