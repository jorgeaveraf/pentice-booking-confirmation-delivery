import asyncio
import fcntl
import hashlib
import os
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from app.dispatcher import Dispatcher
from app.domain import (
    BookingInput,
    Conflict,
    Envelope,
    LostAck,
    Offline,
)
from app.migration import open_repositories

STATIC = Path(__file__).parent / "static"


class DemoStaticFiles(StaticFiles):
    """Never reuse a demo asset without fetching the current image's bytes."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-store"
        return response


class GuestControl(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    online: bool | None = None
    dropNextAck: bool | None = None


def create_app(
    data_dir=None, delivery_client=None, start_worker=True, retry_base=None, retry_cap=None
):
    directory = Path(data_dir or os.getenv("DATA_DIR", "data"))
    # A fresh HTML document must not reuse CSS/JS from an older container at the
    # same localhost origin. Content-derived URLs also bypass legacy cached URLs
    # that were served before the no-store policy existed.
    revision = hashlib.sha256(
        (STATIC / "style.css").read_bytes() + b"\0" + (STATIC / "app.js").read_bytes()
    ).hexdigest()[:20]
    index_html = (STATIC / "index.html").read_text().replace(
        'href="/static/style.css"', f'href="/static/style.css?v={revision}"'
    ).replace('src="/static/app.js"', f'src="/static/app.js?v={revision}"')

    @asynccontextmanager
    async def lifespan(app):
        await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
        ownership = await asyncio.to_thread(open, directory / ".owner.lock", "a")
        try:
            # A second instance fails rather than silently corrupting the single-owner snapshot.
            fcntl.flock(ownership, fcntl.LOCK_EX | fcntl.LOCK_NB)
            app.state.bookings, app.state.guest = await open_repositories(directory)
            client = delivery_client or httpx.AsyncClient(
                base_url="http://127.0.0.1:8000",
                timeout=2,
                trust_env=False,
                limits=httpx.Limits(max_connections=128, max_keepalive_connections=64),
            )
            dispatcher = Dispatcher(
                app.state.bookings,
                client,
                base=retry_base or float(os.getenv("RETRY_BASE_SECONDS", "1")),
                cap=retry_cap or float(os.getenv("RETRY_CAP_SECONDS", "30")),
                workers=int(os.getenv("DISPATCH_WORKERS", "32")),
                available=lambda: app.state.guest.online,
            )
            app.state.dispatcher = dispatcher
            if start_worker:
                await dispatcher.start()
            try:
                yield
            finally:
                await dispatcher.close()
                await app.state.bookings.store.close()
                await app.state.guest.store.close()
                if delivery_client is None:
                    await client.aclose()
        finally:
            ownership.close()

    app = FastAPI(title="Booking Confirmation Delivery", version="0.1.0", lifespan=lifespan)

    @app.exception_handler(Conflict)
    async def conflict_handler(request, error):
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=409, content={"detail": str(error)})

    @app.exception_handler(OSError)
    async def storage_handler(request, error):
        import logging

        logging.getLogger(__name__).exception("Persistent storage unavailable")
        from fastapi.responses import JSONResponse

        return JSONResponse(
            status_code=503,
            content={
                "detail": "Storage unavailable; request not confirmed. Retry the same reservationId."
            },
        )

    @app.get("/health")
    async def health():
        app.state.bookings.store.check_health()
        app.state.guest.store.check_health()
        if start_worker and not app.state.dispatcher.healthy():
            raise HTTPException(503, "Dispatcher is not running")
        return {"status": "ok"}

    @app.post("/bookings", status_code=201)
    async def create_booking(request: BookingInput, response: Response):
        async def persist_and_enqueue():
            booking, created = await app.state.bookings.create(request)
            if created:
                app.state.dispatcher.enqueue(booking["deliveryId"])
            return booking, created

        # Losing the caller must not leave a committed reservation unscheduled.
        accepting = asyncio.create_task(persist_and_enqueue())
        try:
            booking, created = await asyncio.shield(accepting)
        except asyncio.CancelledError:
            await asyncio.shield(accepting)
            raise
        response.status_code = 201 if created else 200
        return {key: booking[key] for key in ("reservationId", "deliveryId", "status")}

    @app.post("/internal/guest/deliver")
    async def deliver(envelope: Envelope):
        try:
            return await app.state.guest.receive(envelope)
        except Offline:
            raise HTTPException(503, "Simulated guest is offline") from None
        except LostAck:
            raise HTTPException(503, "Receipt saved; simulated acknowledgement was lost") from None

    def guest_view(limit=50, offset=0, delivery_id=None):
        guest = app.state.guest
        return {
            "online": guest.online,
            "dropNextAck": guest.drop_next_ack,
            "inbox": guest.page(limit, offset, delivery_id),
        }

    @app.patch("/demo/guest")
    async def control_guest(control: GuestControl):
        await app.state.guest.set_control(control.model_dump(exclude_none=True))
        app.state.dispatcher.notify_availability()
        return guest_view()

    @app.get("/demo/state")
    async def demo_state(
        limit: int = Query(50, ge=1, le=1000),
        offset: int = Query(0, ge=0),
        reservationId: str | None = None,
        matchReceipts: bool = False,
    ):
        repository = app.state.bookings
        records = repository.page(limit, offset, reservationId)
        delivery_id = (
            records[0]["deliveryId"]
            if reservationId and records
            else ("" if reservationId else None)
        )
        guest = guest_view(limit, offset, delivery_id)
        if matchReceipts:
            # Join only the actually received copies, never the sender's code.
            # Default pagination stays unchanged for the independent inbox audit.
            guest["inbox"] = [
                app.state.guest.inbox[record["deliveryId"]].copy()
                for record in records
                if record["deliveryId"] in app.state.guest.inbox
            ]
        return {
            "bookings": [
                {key: value for key, value in record.items() if key != "confirmationCode"}
                for record in records
            ],
            "guest": guest,
            "totals": {
                "bookings": len(repository.records),
                "pending": len(repository.pending),
                "acked": len(repository.records) - len(repository.pending),
                "inbox": len(app.state.guest.inbox),
            },
            "pagination": {
                "limit": limit,
                "offset": offset,
                "nextOffset": offset + limit if offset + limit < len(repository.records) else None,
            },
            "delivery": {
                "paused": not app.state.guest.online,
                "reason": "guest_offline" if not app.state.guest.online else None,
                "parked": len(app.state.dispatcher.parked),
                "nextProbeSeconds": app.state.dispatcher.probe_interval,
            },
        }

    @app.get("/", include_in_schema=False)
    async def index():
        return HTMLResponse(index_html, headers={"Cache-Control": "no-store"})

    app.mount("/static", DemoStaticFiles(directory=STATIC, check_dir=False), name="static")

    @app.get("/{code}")
    async def lookup(code: str):
        booking = app.state.bookings.lookup(code)
        if booking is None:
            raise HTTPException(404, "Confirmation code not found")
        return {
            key: booking[key] for key in ("reservationId", "guest", "confirmationCode", "createdAt")
        }

    return app


app = create_app()
