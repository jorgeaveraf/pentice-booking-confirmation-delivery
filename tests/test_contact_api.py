import asyncio

import httpx
import pytest

from app.domain import Ack, Conflict, Envelope
from app.main import create_app


@pytest.mark.parametrize(
    "first,second",
    [
        (
            {"guest": "old@example.test", "channel": "EMAIL"},
            {"guest": "+15555550123", "channel": "SMS"},
        ),
        (
            {"guest": "+15555550123", "channel": "SMS"},
            {"guest": "new@example.test", "channel": "EMAIL"},
        ),
    ],
)
async def test_switch_channel_before_ack_only_latest_receives(api, first, second):
    app, client = api
    await client.patch("/demo/guest", json={"online": False})
    created = await client.post("/bookings", json={"reservationId": "CHANGE", **first})
    identity = created.json()["deliveryId"]
    original = await app.state.bookings.get(identity)
    response = await client.patch("/bookings/CHANGE/contact", json={**second, "expectedVersion": 1})
    assert response.status_code == 200
    assert response.json()["contactVersion"] == 2
    assert response.json()["deliveryId"] == identity
    assert not app.state.guest.inbox
    await client.patch("/demo/guest", json={"online": True})
    await app.state.dispatcher.deliver_once(identity)
    record = await app.state.bookings.get(identity)
    assert record["status"] == "ACKED"
    assert record["confirmationCode"] == original["confirmationCode"]
    assert len(app.state.guest.inbox) == 1
    receipt = app.state.guest.inbox[identity]
    assert receipt["guest"] == second["guest"] and receipt["channel"] == second["channel"]
    assert receipt["contactVersion"] == 2
    assert (
        await client.patch("/bookings/CHANGE/contact", json={**first, "expectedVersion": 2})
    ).status_code == 409
    assert len(app.state.guest.inbox) == 1


async def test_lost_ack_can_change_contact_without_old_visible_effect(api):
    app, client = api
    result = await client.post(
        "/bookings", json={"reservationId": "LOST", "guest": "old@example.test"}
    )
    identity = result.json()["deliveryId"]
    original = await app.state.bookings.get(identity)
    old = Envelope(**{k: original[k] for k in Envelope.model_fields})
    await client.patch("/demo/guest", json={"dropNextAck": True})
    await app.state.dispatcher.deliver_once(identity)
    assert app.state.guest.staged[identity]["guest"] == "old@example.test"
    assert app.state.guest.inbox == {}
    changed = await client.patch(
        "/bookings/LOST/contact",
        json={"guest": "+15555550124", "channel": "SMS", "expectedVersion": 1},
    )
    assert changed.status_code == 200
    stale = await client.post("/internal/guest/prepare", json=old.model_dump())
    assert stale.status_code == 409
    stale_publish = await client.post("/internal/guest/publish", json=old.model_dump())
    assert stale_publish.status_code == 409
    with pytest.raises(Conflict):
        await app.state.bookings.authorize(
            Ack(deliveryId=identity, reservationId="LOST", acknowledged=True)
        )
    await app.state.dispatcher.deliver_once(identity)
    assert app.state.guest.inbox[identity]["guest"] == "+15555550124"
    assert len(app.state.guest.inbox) == 1
    await app.state.dispatcher.deliver_once(identity)
    assert len(app.state.guest.inbox) == 1


async def test_contact_update_wins_against_inflight_old_ack(api):
    app, client = api
    result = await client.post(
        "/bookings", json={"reservationId": "RACE", "guest": "old@example.test"}
    )
    identity = result.json()["deliveryId"]
    staged = asyncio.Event()
    release = asyncio.Event()
    transport = httpx.ASGITransport(app=app)

    async def intercepted(request):
        response = await transport.handle_async_request(request)
        await response.aread()
        if request.url.path == "/internal/guest/prepare":
            staged.set()
            await release.wait()
        return response

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(intercepted), base_url="http://test"
    ) as delayed:
        app.state.dispatcher.client = delayed
        running = asyncio.create_task(app.state.dispatcher.deliver_once(identity))
        await asyncio.wait_for(staged.wait(), 2)
        response = await client.patch(
            "/bookings/RACE/contact",
            json={"guest": "new@example.test", "channel": "EMAIL", "expectedVersion": 1},
        )
        assert response.status_code == 200
        release.set()
        await running
    assert not app.state.guest.inbox
    assert (await app.state.bookings.get(identity))["status"] == "PENDING"
    app.state.dispatcher.client = client
    await app.state.dispatcher.deliver_once(identity)
    assert app.state.guest.inbox[identity]["guest"] == "new@example.test"
    assert len(app.state.guest.inbox) == 1


async def test_lost_publish_receipt_and_restart_does_not_duplicate(tmp_path):
    identity = None
    for phase in range(2):
        app = create_app(tmp_path, start_worker=False)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                app.state.dispatcher.client = client
                if phase == 0:
                    result = await client.post(
                        "/bookings",
                        json={"reservationId": "FINAL", "guest": "+15555550125", "channel": "SMS"},
                    )
                    identity = result.json()["deliveryId"]
                    transport = httpx.ASGITransport(app=app)

                    async def dropped(request):
                        response = await transport.handle_async_request(request)
                        await response.aread()
                        if request.url.path == "/internal/guest/publish":
                            raise httpx.ReadError(
                                "Injected lost publication receipt", request=request
                            )
                        return response

                    async with httpx.AsyncClient(
                        transport=httpx.MockTransport(dropped), base_url="http://test"
                    ) as uncertain:
                        app.state.dispatcher.client = uncertain
                        await app.state.dispatcher.deliver_once(identity)
                    assert (await app.state.bookings.get(identity))["status"] == "FINALIZING"
                    assert len(app.state.guest.inbox) == 1
                else:
                    assert identity in app.state.bookings.pending
                    assert (await app.state.bookings.get(identity))["status"] == "FINALIZING"
                    await app.state.dispatcher.deliver_once(identity)
                    assert (await app.state.bookings.get(identity))["status"] == "ACKED"
                    assert len(app.state.guest.inbox) == 1
                    assert app.state.guest.inbox[identity]["channel"] == "SMS"


async def test_stale_contact_edit_and_invalid_phone_do_not_mutate(api):
    app, client = api
    result = await client.post(
        "/bookings", json={"reservationId": "CAS", "guest": "old@example.test"}
    )
    identity = result.json()["deliveryId"]
    assert (
        await client.patch(
            "/bookings/CAS/contact",
            json={"guest": "+15555550123", "channel": "SMS", "expectedVersion": 5},
        )
    ).status_code == 409
    assert (
        await client.patch(
            "/bookings/CAS/contact",
            json={"guest": "not-a-phone", "channel": "SMS", "expectedVersion": 1},
        )
    ).status_code == 422
    assert (await app.state.bookings.get(identity))["contactVersion"] == 1
    assert app.state.guest.inbox == {}


async def test_legacy_already_visible_receipt_is_reconciled_not_redirected(api):
    app, client = api
    response = await client.post(
        "/bookings", json={"reservationId": "LEGACY", "guest": "old@example.test"}
    )
    identity = response.json()["deliveryId"]
    record = await app.state.bookings.get(identity)
    await app.state.guest.receive(Envelope(**{k: record[k] for k in Envelope.model_fields}))
    changed = await client.patch(
        "/bookings/LEGACY/contact",
        json={"guest": "new@example.test", "channel": "EMAIL", "expectedVersion": 1},
    )
    assert changed.status_code == 409
    assert (await app.state.bookings.get(identity))["status"] == "ACKED"
    assert app.state.guest.inbox[identity]["guest"] == "old@example.test"
    assert len(app.state.guest.inbox) == 1
