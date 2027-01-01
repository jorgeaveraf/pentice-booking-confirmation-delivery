import asyncio
import logging
import time

import httpx

from app.domain import Ack, Conflict, Envelope, retry_delay

log = logging.getLogger(__name__)


class Dispatcher:
    def __init__(self, bookings, client, base=1.0, cap=30.0, workers=32, available=None):
        self.bookings = bookings
        self.client = client
        self.base = base
        self.cap = cap
        self.worker_count = workers
        self.queue = asyncio.PriorityQueue()
        self.queued = set()
        self.wake = asyncio.Event()
        self.tasks = []
        self.task = None
        self.available = available
        self.parked = set()
        self.availability_event = asyncio.Event()
        self.probe_interval = max(0.01, min(5.0, cap))

    def is_available(self):
        return self.available is None or self.available()

    def notify_availability(self):
        if self.is_available():
            parked, self.parked = self.parked, set()
            for identity in parked:
                self.enqueue(identity)
        self.availability_event.set()
        self.wake.set()

    async def watch_availability(self):
        # One shared recheck, not one failed delivery per queued booking. Pending
        # records remain durable. The periodic fallback also recovers a missed signal.
        while True:
            try:
                await asyncio.wait_for(self.availability_event.wait(), self.probe_interval)
            except TimeoutError:
                pass
            self.availability_event.clear()
            if self.is_available() and self.parked:
                parked, self.parked = self.parked, set()
                for identity in parked:
                    self.enqueue(identity)

    async def start(self):
        for identity in self.bookings.pending:
            record = await self.bookings.get(identity)
            self.enqueue(identity, record["nextAttemptAt"])
        self.tasks = [
            asyncio.create_task(self.run(), name=f"confirmation-dispatcher-{n}")
            for n in range(self.worker_count)
        ]
        self.task = self.tasks[0]
        if self.available is not None:
            self.tasks.append(
                asyncio.create_task(self.watch_availability(), name="guest-availability")
            )

    def enqueue(self, delivery_id, due=0):
        if not self.is_available():
            self.parked.add(delivery_id)
            return
        if delivery_id not in self.queued:
            self.queued.add(delivery_id)
            self.queue.put_nowait((due, delivery_id))
            self.wake.set()

    async def close(self):
        for task in self.tasks:
            task.cancel()
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)
        self.tasks = []

    def healthy(self):
        return bool(self.tasks) and all(not task.done() for task in self.tasks)

    async def run(self):
        while True:
            due, identity = await self.queue.get()
            try:
                if not self.is_available():
                    self.queued.discard(identity)
                    self.parked.add(identity)
                    continue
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
                self.queued.discard(identity)
                try:
                    await self.deliver_once(identity)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("Delivery failed; durable pending confirmation retained")
                    self.enqueue(identity, time.time() + self.cap)
            finally:
                self.queue.task_done()

    async def deliver_once(self, identity):
        record = await self.bookings.get(identity)
        if not record or record["status"] == "ACKED":
            return
        if not self.is_available():
            self.parked.add(identity)
            return
        due = time.time() + retry_delay(record["attempts"] + 1, self.base, self.cap)
        record = await self.bookings.attempt(identity, due)
        if not record:
            return
        envelope = Envelope(**{key: record[key] for key in Envelope.model_fields})
        try:
            if record["status"] == "PENDING":
                response = await self.client.post(
                    "/internal/guest/prepare", json=envelope.model_dump()
                )
                response.raise_for_status()
                ack = Ack.model_validate(response.json())
                if (
                    ack.deliveryId != identity
                    or ack.reservationId != record["reservationId"]
                    or ack.contactVersion != record["contactVersion"]
                ):
                    raise ValueError("Mismatched acknowledgement")
                record = await self.bookings.authorize(ack)
                envelope = Envelope(**{key: record[key] for key in Envelope.model_fields})
            response = await self.client.post("/internal/guest/publish", json=envelope.model_dump())
            response.raise_for_status()
            receipt = Ack.model_validate(response.json())
            if (
                receipt.deliveryId != identity
                or receipt.reservationId != record["reservationId"]
                or receipt.contactVersion != record["contactVersion"]
            ):
                raise ValueError("Mismatched publication receipt")
            await self.bookings.acknowledge(receipt)
        except Conflict:
            # An accepted contact edit superseded the in-flight preparation.
            # Re-resolve the target; never replay the captured old envelope.
            self.enqueue(identity)
        except (httpx.HTTPError, ValueError) as error:
            message = "Guest unavailable or acknowledgement lost"
            if isinstance(error, ValueError):
                message = "Invalid acknowledgement; delivery remains pending"
            await self.bookings.error(identity, message)
            self.enqueue(identity, due)
