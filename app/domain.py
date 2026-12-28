import re
import secrets
import string
import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.storage import JsonStore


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


class Bookings:
    def __init__(self, store: JsonStore):
        self.store = store

    async def create(self, request: BookingInput):
        def insert(state):
            existing = state["bookings"].get(request.reservationId)
            if existing:
                if existing["guest"] != request.guest:
                    raise Conflict("reservationId already belongs to a different booking payload")
                return existing, False
            codes = {item["confirmationCode"] for item in state["bookings"].values()}
            for _ in range(1000):
                code = code_candidate()
                if code not in codes:
                    break
            else:
                raise RuntimeError("Could not allocate a unique confirmation code")
            record = BookingRecord(
                **request.model_dump(),
                confirmationCode=code,
                deliveryId=str(uuid.uuid4()),
                createdAt=now(),
            ).model_dump()
            state["bookings"][request.reservationId] = record
            return record, True

        return await self.store.change(insert)

    async def get(self, delivery_id):
        state = await self.store.read()
        return next((b for b in state["bookings"].values() if b["deliveryId"] == delivery_id), None)

    async def attempt(self, delivery_id, next_at):
        def update(state):
            for booking in state["bookings"].values():
                if booking["deliveryId"] == delivery_id and booking["status"] == "PENDING":
                    booking["attempts"] += 1
                    booking["nextAttemptAt"] = next_at
                    return booking

        return await self.store.change(update)

    async def acknowledge(self, ack: Ack):
        def update(state):
            booking = state["bookings"].get(ack.reservationId)
            if not booking or booking["deliveryId"] != ack.deliveryId:
                raise Conflict("Acknowledgement does not match a known delivery")
            if booking["status"] != "ACKED":
                booking.update(
                    status="ACKED", acknowledgedAt=now(), lastError=None, nextAttemptAt=0
                )
            return booking

        return await self.store.change(update)

    async def error(self, delivery_id, message):
        def update(state):
            for booking in state["bookings"].values():
                if booking["deliveryId"] == delivery_id and booking["status"] == "PENDING":
                    booking["lastError"] = message

        await self.store.change(update)


class Guest:
    def __init__(self, store):
        self.store = store

    async def receive(self, envelope: Envelope):
        def deliver(state):
            if not state["online"]:
                raise Offline()
            existing = state["inbox"].get(envelope.deliveryId)
            if existing:
                original = {key: existing[key] for key in Envelope.model_fields}
                if original != envelope.model_dump():
                    raise Conflict("Delivery identity reused with different content")
            else:
                state["inbox"][envelope.deliveryId] = InboxItem(
                    **envelope.model_dump(), receivedAt=now()
                ).model_dump()
            drop = state["dropNextAck"]
            state["dropNextAck"] = False
            return drop

        drop = await self.store.change(deliver)
        if drop:
            raise LostAck()
        return Ack(
            deliveryId=envelope.deliveryId, reservationId=envelope.reservationId, acknowledged=True
        )
