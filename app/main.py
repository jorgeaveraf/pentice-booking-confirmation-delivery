import asyncio
import fcntl
import os
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from app.dispatcher import Dispatcher
from app.domain import (
    BookingInput,
    Bookings,
    BookingState,
    Conflict,
    Envelope,
    Guest,
    GuestState,
    LostAck,
    Offline,
)
from app.storage import JsonStore

STATIC = Path(__file__).parent / "static"


class GuestControl(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    online: bool | None = None
    dropNextAck: bool | None = None


def create_app(
    data_dir=None, delivery_client=None, start_worker=True, retry_base=None, retry_cap=None
):
    directory = Path(data_dir or os.getenv("DATA_DIR", "data"))

    @asynccontextmanager
    async def lifespan(app):
        await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
        ownership = await asyncio.to_thread(open, directory / ".owner.lock", "a")
        try:
            # A second instance fails rather than silently corrupting the single-owner snapshot.
            fcntl.flock(ownership, fcntl.LOCK_EX | fcntl.LOCK_NB)
            present = await asyncio.to_thread(
                lambda: [(directory / name).exists() for name in ("bookings.json", "guest.json")]
            )
            if any(present) and not all(present):
                raise RuntimeError("Incomplete snapshot pair; restore both files before starting")
            sender = JsonStore(
                directory / "bookings.json",
                {"version": 1, "bookings": {}},
                lambda state: BookingState.model_validate(state).model_dump(),
            )
            receiver = JsonStore(
                directory / "guest.json",
                {"version": 1, "inbox": {}},
                lambda state: GuestState.model_validate(state).model_dump(),
            )
            await sender.open()
            await receiver.open()
            app.state.bookings = Bookings(sender)
            app.state.guest = Guest(receiver)
            client = delivery_client or httpx.AsyncClient(
                base_url="http://127.0.0.1:8000",
                timeout=2,
                trust_env=False,
            )
            dispatcher = Dispatcher(
                app.state.bookings,
                client,
                base=retry_base or float(os.getenv("RETRY_BASE_SECONDS", "1")),
                cap=retry_cap or float(os.getenv("RETRY_CAP_SECONDS", "30")),
            )
            app.state.dispatcher = dispatcher
            if start_worker:
                await dispatcher.start()
            try:
                yield
            finally:
                await dispatcher.close()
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
        worker = app.state.dispatcher.task
        if start_worker and (worker is None or worker.done()):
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

    async def guest_view():
        state = await app.state.guest.store.read()
        return {
            **{key: state[key] for key in ("online", "dropNextAck")},
            "inbox": list(state["inbox"].values()),
        }

    @app.patch("/demo/guest")
    async def control_guest(control: GuestControl):
        changes = control.model_dump(exclude_none=True)
        await app.state.guest.store.change(lambda state: state.update(changes))
        return await guest_view()

    @app.get("/demo/state")
    async def demo_state():
        state = await app.state.bookings.store.read()
        return {
            "bookings": [
                {key: value for key, value in booking.items() if key != "confirmationCode"}
                for booking in state["bookings"].values()
            ],
            "guest": await guest_view(),
        }

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC, check_dir=False), name="static")

    @app.get("/{code}")
    async def lookup(code: str):
        state = await app.state.bookings.store.read()
        booking = next(
            (b for b in state["bookings"].values() if b["confirmationCode"] == code.upper()), None
        )
        if booking is None:
            raise HTTPException(404, "Confirmation code not found")
        return {
            key: booking[key] for key in ("reservationId", "guest", "confirmationCode", "createdAt")
        }

    return app


app = create_app()
