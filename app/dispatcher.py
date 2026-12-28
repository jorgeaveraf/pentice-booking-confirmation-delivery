import asyncio
import logging
import time

import httpx

from app.domain import Ack, Envelope, retry_delay

log = logging.getLogger(__name__)


class Dispatcher:
    def __init__(self, bookings, client, base=1.0, cap=30.0):
        self.bookings = bookings
        self.client = client
        self.base = base
        self.cap = cap
        self.queue = asyncio.PriorityQueue()
        self.wake = asyncio.Event()
        self.task = None

    async def start(self):
        state = await self.bookings.store.read()
        for booking in state["bookings"].values():
            if booking["status"] == "PENDING":
                self.enqueue(booking["deliveryId"], booking["nextAttemptAt"])
        self.task = asyncio.create_task(self.run(), name="confirmation-dispatcher")

    def enqueue(self, delivery_id, due=0):
        self.queue.put_nowait((due, delivery_id))
        self.wake.set()

    async def close(self):
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass

    async def run(self):
        while True:
            due, identity = await self.queue.get()
            self.wake.clear()
            delay = due - time.time()
            if delay > 0:
                try:
                    await asyncio.wait_for(self.wake.wait(), timeout=delay)
                except TimeoutError:
                    pass
                else:
                    self.queue.put_nowait((due, identity))
                    continue
            try:
                await self.deliver_once(identity)
            except asyncio.CancelledError:
                raise
            except Exception:
                # Storage errors do not drop durable work; keep retrying, expose a log.
                log.exception("Delivery processing failed; retaining pending confirmation")
                self.enqueue(identity, time.time() + self.cap)

    async def deliver_once(self, identity):
        record = await self.bookings.get(identity)
        if not record or record["status"] == "ACKED":
            return
        due = time.time() + retry_delay(record["attempts"] + 1, self.base, self.cap)
        record = await self.bookings.attempt(identity, due)
        if not record:
            return
        envelope = Envelope(**{key: record[key] for key in Envelope.model_fields})
        try:
            response = await self.client.post("/internal/guest/deliver", json=envelope.model_dump())
            response.raise_for_status()
            ack = Ack.model_validate(response.json())
            if ack.deliveryId != identity or ack.reservationId != record["reservationId"]:
                raise ValueError("Mismatched acknowledgement")
            await self.bookings.acknowledge(ack)
        except (httpx.HTTPError, ValueError) as error:
            message = "Guest unavailable or acknowledgement lost"
            if isinstance(error, ValueError):
                message = "Invalid acknowledgement; delivery remains pending"
            await self.bookings.error(identity, message)
            self.enqueue(identity, due)
