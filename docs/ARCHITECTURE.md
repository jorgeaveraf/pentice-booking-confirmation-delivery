# Proposed architecture and guarantees

Status: design only, not an implemented or verified service.

## Components

Two small local Compose services use the same codebase/image:

1. **Booking API** receives bookings and runs one durable-outbox dispatcher.
2. **Simulated guest** accepts delivery attempts, stores its visible inbox and deduplication state, and acknowledges delivery. Demo controls simulate offline behavior and lost acknowledgements.

The transport destination is a fixed local Compose service, not a callback URL supplied with a booking. No real email, push, webhook provider or customer contact is used.

```mermaid
sequenceDiagram
    participant Client
    participant API as Booking API
    participant Files as API file store
    participant Guest as Simulated guest
    participant Inbox as Guest file store
    Client->>API: POST booking
    API->>Files: Atomically persist booking + code + pending delivery
    API-->>Client: Reservation accepted (no confirmation code)
    loop Until acknowledgement
        API->>Guest: Stable delivery ID + confirmation
        Guest->>Inbox: Store once or recognize existing item
        Guest-->>API: Acknowledge persisted delivery
        API->>Files: Mark acknowledgement
    end
    Client->>API: GET by code
    API-->>Client: Booking details
```

The exact wire-level ACK endpoint/protocol will be fixed in the implementation contract. An explicit guest-to-server acknowledgement or a validated guest response are both permitted by the brief; the chosen protocol must be tested for response loss.

## Atomicity without a database

The API owns a single JSON snapshot containing bookings, code index and outbox. A write holds an asynchronous lock, writes a temporary file, and atomically replaces the previous snapshot. Blocking disk work is delegated to a thread, not executed on the event loop. Crash durability details, including fsync, must be implemented and tested before claiming recovery guarantees.

A separate guest snapshot owns the inbox and processed delivery IDs. The observable one-time effect is the persisted inbox item itself. It is committed with the deduplication record, before ACK. Do not model a separate irreversible external notification and claim it is atomic with a file write.

Use one owning API process/Uvicorn worker. This design does not support multiple API processes sharing the same files; no cross-process lock or distributed guarantee is claimed. Volumes preserve files across container restarts. Corrupt/unwritable storage must fail clearly rather than silently reset an inventory and reuse codes.

## Identity and retry semantics

- A reservationId is the stable request identity. Identical retries return the existing booking; conflicting payloads fail with409.
- A random five-character uppercase alphanumeric code is checked against the persisted code index while holding the write lock. A forced collision regenerates a candidate, never overwrites another booking.
- Each booking has one stable delivery ID. Every transport retry carries that ID and the same confirmation.
- A persisted pending entry remains pending until valid ACK. Never consider an HTTP attempt alone proof of acknowledgement unless the selected protocol explicitly validates the guest's durable receipt.
- Use increasing retry intervals with a capped maximum delay. Do not impose a retry-count limit or TTL that would violate indefinite retry until ACK.
- On sender startup, recover pending entries. Receiver restarts preserve inbox/deduplication, allowing duplicate attempts to be acknowledged without another visible item.

## What exactly-once means here

Transport attempts are at least once. A guest can receive repeated HTTP packets when an ACK is lost. The simulated protocol produces one visible persisted inbox item by receiver deduplication. This is the explicit interpretation of “never receive the same confirmation twice”; literal never-repeated network reception is not guaranteed by retry plus ACK alone.

Eventual delivery requires eventual availability, an ACK-capable receiver and retained storage. The system cannot force delivery while a guest is permanently offline or refuses to acknowledge.

## API and demo boundary

Planned core: POST /bookings; GET /:code; guest delivery and ACK protocol. Creation responses must not reveal the confirmation code through JSON, headers or a Location URL. Operational identifiers may be returned for observing delivery state.

Health/status and demo controls are scoped extras. The optional panel calls these same documented APIs and does not introduce a second implementation of delivery logic. Synthetic local data only; production authentication, external provider integration and public deployment are excluded.

## Technical references

- FastAPI container deployment: https://fastapi.tiangolo.com/deployment/docker/
- Python asynchronous thread offloading: https://docs.python.org/3.12/library/asyncio-task.html#asyncio.to_thread
- Redis describes itself as an in-memory store/database/message broker: https://redis.io/docs/latest/get-started/
