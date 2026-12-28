import asyncio
import re
import secrets
import string
import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.journal import AppendJournal


def now():
    return datetime.now(UTC).isoformat()


def code_candidate():
    return "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(5))


def retry_delay(attempt: int, base: float, cap: float):
    return min(cap, base * 2 ** min(max(attempt - 1, 0), 20))


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BookingInput(StrictModel):
    reservationId: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    guest: str = Field(min_length=3, max_length=254)

    @field_validator("guest", mode="before")
    @classmethod
    def contact(cls, value):
        if not isinstance(value, str):
            raise ValueError("guest must be a synthetic email contact")
        value = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("guest must be an email-shaped synthetic contact")
        return value


class BookingRecord(BookingInput):
    confirmationCode: str = Field(pattern=r"^[A-Z0-9]{5}$")
    deliveryId: str
    status: Literal["PENDING", "ACKED"] = "PENDING"
    attempts: int = Field(default=0, ge=0)
    createdAt: str
    acknowledgedAt: str | None = None
    nextAttemptAt: float = 0
    lastError: str | None = None


class BookingState(StrictModel):
    version: Literal[1] = 1
    bookings: dict[str, BookingRecord] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique(self):
        codes, deliveries = set(), set()
        for key, booking in self.bookings.items():
            if (
                key != booking.reservationId
                or booking.confirmationCode in codes
                or booking.deliveryId in deliveries
            ):
                raise ValueError("Invalid or duplicate booking identity")
            codes.add(booking.confirmationCode)
            deliveries.add(booking.deliveryId)
        return self


class Envelope(BookingInput):
    deliveryId: str = Field(min_length=1, max_length=80)
    confirmationCode: str = Field(pattern=r"^[A-Z0-9]{5}$")


class InboxItem(Envelope):
    receivedAt: str


class GuestState(StrictModel):
    version: Literal[1] = 1
    online: bool = True
    dropNextAck: bool = False
    inbox: dict[str, InboxItem] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_ids(self):
        for key, item in self.inbox.items():
            if key != item.deliveryId:
                raise ValueError("Invalid guest delivery identity")
        return self


class Ack(StrictModel):
    deliveryId: str
    reservationId: str
    acknowledged: Literal[True]


class Conflict(Exception):
    pass


class Offline(Exception):
    pass


class LostAck(Exception):
    pass


async def commit(store, event):
    """Retain repository identity locks until the accepted append has settled."""
    writing = asyncio.create_task(store.append(event))
    try:
        await asyncio.shield(writing)
    except asyncio.CancelledError:
        await asyncio.shield(writing)
        raise


class Bookings:
    """Single-owner indexes; only changed records enter the durable journal."""

    def __init__(self, path):
        self.records = {}
        self.codes = {}
        self.deliveries = {}
        self.order = []
        self.pending = set()
        self.reserved_codes = set()
        self.reserved_deliveries = set()
        self.locks = [asyncio.Lock() for _ in range(256)]
        self.initialized = False
        self.store = AppendJournal(path, self.apply)

    async def open(self):
        existed = self.store.path.exists()
        await self.store.open()
        if not self.initialized:
            if existed:
                await self.store.close()
                raise ValueError("Booking journal has no initialization record")
            await commit(self.store, {"op": "init", "version": 1})

    def apply(self, event):
        operation = event.get("op")
        if operation == "init":
            if self.initialized or event != {"op": "init", "version": 1}:
                raise ValueError("Invalid booking journal initialization")
            self.initialized = True
            return
        if not self.initialized:
            raise ValueError("Booking data precedes initialization")
        if operation == "create":
            record = BookingRecord.model_validate(event["record"]).model_dump()
            identity = record["reservationId"]
            if (
                identity in self.records
                or record["confirmationCode"] in self.codes
                or record["deliveryId"] in self.deliveries
            ):
                raise ValueError("Duplicate persisted booking identity")
            self.codes[record["confirmationCode"]] = identity
            self.deliveries[record["deliveryId"]] = identity
            self.order.append(identity)
        elif operation == "patch":
            identity = event["reservationId"]
            changes = event["changes"]
            if set(changes) - {
                "attempts",
                "nextAttemptAt",
                "lastError",
                "status",
                "acknowledgedAt",
            }:
                raise ValueError("Immutable booking fields cannot be patched")
            original = self.records[identity]
            record = BookingRecord.model_validate({**original, **changes}).model_dump()
            if original["status"] == "ACKED" and record["status"] != "ACKED":
                raise ValueError("Acknowledged booking cannot become pending")
        else:
            raise ValueError("Unknown booking event")
        self.records[identity] = record
        if record["status"] == "PENDING":
            self.pending.add(record["deliveryId"])
        else:
            self.pending.discard(record["deliveryId"])

    def _lock(self, identity):
        return self.locks[hash(identity) % len(self.locks)]

    async def create(self, request: BookingInput):
        async with self._lock(request.reservationId):
            self.store.check_health()
            existing = self.records.get(request.reservationId)
            if existing:
                if existing["guest"] != request.guest:
                    raise Conflict("reservationId already belongs to a different booking payload")
                return existing.copy(), False
            for _ in range(1000):
                code = code_candidate()
                if code not in self.codes and code not in self.reserved_codes:
                    break
            else:
                raise RuntimeError("Could not allocate a unique confirmation code")
            delivery = str(uuid.uuid4())
            while delivery in self.deliveries or delivery in self.reserved_deliveries:
                delivery = str(uuid.uuid4())
            self.reserved_codes.add(code)
            self.reserved_deliveries.add(delivery)
            record = BookingRecord(
                **request.model_dump(), confirmationCode=code, deliveryId=delivery, createdAt=now()
            ).model_dump()
            try:
                await commit(self.store, {"op": "create", "record": record})
            finally:
                self.reserved_codes.discard(code)
                self.reserved_deliveries.discard(delivery)
            return record.copy(), True

    async def get(self, delivery_id):
        self.store.check_health()
        identity = self.deliveries.get(delivery_id)
        return self.records[identity].copy() if identity is not None else None

    def lookup(self, code):
        self.store.check_health()
        identity = self.codes.get(code.upper())
        return self.records[identity].copy() if identity is not None else None

    def page(self, limit=50, offset=0, reservation_id=None):
        self.store.check_health()
        if reservation_id is not None:
            record = self.records.get(reservation_id)
            return [record.copy()] if record else []
        stop = max(0, len(self.order) - offset)
        return [
            self.records[key].copy() for key in reversed(self.order[max(0, stop - limit) : stop])
        ]

    async def attempt(self, delivery_id, next_at):
        identity = self.deliveries.get(delivery_id)
        if identity is None:
            return None
        async with self._lock(identity):
            self.store.check_health()
            record = self.records[identity]
            if record["status"] != "PENDING":
                return None
            await commit(
                self.store,
                {
                    "op": "patch",
                    "reservationId": identity,
                    "changes": {"attempts": record["attempts"] + 1, "nextAttemptAt": next_at},
                },
            )
            return self.records[identity].copy()

    async def acknowledge(self, ack: Ack):
        async with self._lock(ack.reservationId):
            self.store.check_health()
            record = self.records.get(ack.reservationId)
            if record is None or record["deliveryId"] != ack.deliveryId:
                raise Conflict("Acknowledgement does not match a known delivery")
            if record["status"] != "ACKED":
                await commit(
                    self.store,
                    {
                        "op": "patch",
                        "reservationId": ack.reservationId,
                        "changes": {
                            "status": "ACKED",
                            "acknowledgedAt": now(),
                            "lastError": None,
                            "nextAttemptAt": 0,
                        },
                    },
                )
            return self.records[ack.reservationId].copy()

    async def error(self, delivery_id, message):
        identity = self.deliveries.get(delivery_id)
        if identity is None:
            return
        async with self._lock(identity):
            self.store.check_health()
            record = self.records[identity]
            if record["status"] == "PENDING" and record["lastError"] != message:
                await commit(
                    self.store,
                    {"op": "patch", "reservationId": identity, "changes": {"lastError": message}},
                )


class Guest:
    def __init__(self, path):
        self.inbox = {}
        self.order = []
        self.online = True
        self.drop_next_ack = False
        self.initialized = False
        self.locks = [asyncio.Lock() for _ in range(256)]
        self.controls = asyncio.Lock()
        self.store = AppendJournal(path, self.apply)

    async def open(self):
        existed = self.store.path.exists()
        await self.store.open()
        if not self.initialized:
            if existed:
                await self.store.close()
                raise ValueError("Guest journal has no initialization record")
            await commit(self.store, {"op": "init", "version": 1})

    def apply(self, event):
        operation = event.get("op")
        if operation == "init":
            if self.initialized or event != {"op": "init", "version": 1}:
                raise ValueError("Invalid guest initialization")
            self.initialized = True
            return
        if not self.initialized:
            raise ValueError("Guest event precedes initialization")
        if operation == "receive":
            record = InboxItem.model_validate(event["record"]).model_dump()
            identity = record["deliveryId"]
            if identity in self.inbox:
                raise ValueError("Duplicate inbox identity in journal")
            self.inbox[identity] = record
            self.order.append(identity)
        elif operation == "control":
            changes = event["changes"]
            if set(changes) - {"online", "dropNextAck"} or any(
                type(v) is not bool for v in changes.values()
            ):
                raise ValueError("Invalid guest control event")
            self.online = changes.get("online", self.online)
            self.drop_next_ack = changes.get("dropNextAck", self.drop_next_ack)
        else:
            raise ValueError("Unknown guest event")

    async def set_control(self, changes):
        async with self.controls:
            self.store.check_health()
            if changes:
                await commit(self.store, {"op": "control", "changes": changes})

    def page(self, limit=50, offset=0, delivery_id=None):
        self.store.check_health()
        if delivery_id is not None:
            record = self.inbox.get(delivery_id)
            return [record.copy()] if record else []
        stop = max(0, len(self.order) - offset)
        return [self.inbox[key].copy() for key in reversed(self.order[max(0, stop - limit) : stop])]

    async def receive(self, envelope: Envelope):
        async with self.locks[hash(envelope.deliveryId) % len(self.locks)]:
            self.store.check_health()
            async with self.controls:
                if not self.online:
                    raise Offline()
                drop = self.drop_next_ack
                if drop:
                    await commit(self.store, {"op": "control", "changes": {"dropNextAck": False}})
            existing = self.inbox.get(envelope.deliveryId)
            if existing:
                if {key: existing[key] for key in Envelope.model_fields} != envelope.model_dump():
                    raise Conflict("Delivery identity reused with different content")
            else:
                record = InboxItem(**envelope.model_dump(), receivedAt=now()).model_dump()
                await commit(self.store, {"op": "receive", "record": record})
            if drop:
                raise LostAck()
            return Ack(
                deliveryId=envelope.deliveryId,
                reservationId=envelope.reservationId,
                acknowledged=True,
            )
