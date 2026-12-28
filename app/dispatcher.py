import asyncio
import logging
import time

import httpx

from app.domain import Ack, Envelope, retry_delay

log = logging.getLogger(__name__)


class Dispatcher:
    def __init__(self, bookings, client, base=1.0, cap=30.0, workers=32):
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

    async def start(self):
        for identity in self.bookings.pending:
            record = await self.bookings.get(identity)
            self.enqueue(identity, record["nextAttemptAt"])
        self.tasks = [
            asyncio.create_task(self.run(), name=f"confirmation-dispatcher-{n}")
            for n in range(self.worker_count)
        ]
        self.task = self.tasks[0]

    def enqueue(self, delivery_id, due=0):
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
