# Architecture and guarantees

Status: implemented. Unit/integration, real-container restart and Chromium UI checks passed; evidence and limits are recorded in docs/ACCEPTANCE.md.

## Components

One deployable monolith uses one FastAPI application, one image and one default Compose service:

1. **Booking API** receives bookings and runs a file-backed pending-delivery dispatcher using a native Python asynchronous queue.
2. **Embedded frontend** is plain HTML/CSS/JavaScript served by FastAPI from app/static, on the same origin. No separate frontend server, build pipeline or container.
3. **Simulated guest** is a module and explicitly scoped demo router in this same project. It has a separate persisted inbox/deduplication state and simulates offline behavior and lost acknowledgements. Its logical delivery/ACK boundary is exercised through HTTP or an injected test transport; it is not a production microservice.

The queue coordinates immediate work; it is not the durable source of truth. On startup the dispatcher reconstructs pending work from the file store. No Redis, Celery or external broker.

The transport destination is a fixed local simulator route, not a callback URL supplied with a booking. No real email, push, webhook provider or customer contact is used.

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

Selected protocol: POST /internal/guest/deliver returns a validated JSON ACK containing the same deliveryId and reservationId and acknowledged=true, only after committing the receiver snapshot. Lost-ACK injection commits the inbox but returns HTTP 503. This tests the sender's uncertainty without performing any real external notification.

## Atomicity without a database

The monolith owns a single booking JSON snapshot containing bookings, code index and outbox. A write holds an asynchronous lock, writes a temporary file, and atomically replaces the previous snapshot. Blocking disk work is delegated to a thread, not executed on the event loop. The implementation fsyncs the temporary file and containing directory. Automated tests inject pre-replacement and post-replacement write failures; a post-replacement failure fails closed rather than serving stale memory. Tests do not simulate arbitrary hardware power loss.

A separate guest snapshot owns the inbox and processed delivery IDs. The observable one-time effect is the persisted inbox item itself. It is committed with the deduplication record, before ACK. Do not model a separate irreversible external notification and claim it is atomic with a file write.

Use one owning API process/Uvicorn worker. This design does not support multiple API processes sharing the same files; no cross-process lock or distributed guarantee is claimed. Volumes preserve files across container restarts. Corrupt/unwritable storage must fail clearly rather than silently reset an inventory and reuse codes.

## Identity and retry semantics

- A reservationId is the stable request identity. Identical retries return the existing booking; conflicting payloads fail with409.
- A random five-character uppercase alphanumeric code is checked against the persisted code index while holding the write lock. A forced collision regenerates a candidate, never overwrites another booking.
- Each booking has one stable delivery ID. Every transport retry carries that ID and the same confirmation.
- A persisted pending entry remains pending until valid ACK. Never consider an HTTP attempt alone proof of acknowledgement unless the selected protocol explicitly validates the guest's durable receipt.
- Use increasing retry intervals with a capped maximum delay. Do not impose a retry-count limit or TTL that would violate indefinite retry until ACK.
- On sender startup, recover pending entries. Reloading the simulated receiver preserves its separate inbox/deduplication state, allowing duplicate attempts to be acknowledged without another visible item.

## What exactly-once means here

Transport attempts are at least once. A guest can receive repeated HTTP packets when an ACK is lost. The simulated protocol produces one visible persisted inbox item by receiver deduplication. This is the explicit interpretation of “never receive the same confirmation twice”; literal never-repeated network reception is not guaranteed by retry plus ACK alone.

Eventual delivery requires eventual availability, an ACK-capable receiver and retained storage. The system cannot force delivery while a guest is permanently offline or refuses to acknowledge.

## API and demo boundary

Implemented core: POST /bookings; GET /:code; guest delivery and ACK protocol. Creation responses must not reveal the confirmation code through JSON, headers or a Location URL. Operational identifiers may be returned for observing delivery state.

Health/status and demo controls are scoped extras. The optional panel calls these same documented APIs and does not introduce a second implementation of delivery logic. Synthetic local data only; production authentication, external provider integration and public deployment are excluded.

## Technical references

- FastAPI container deployment: https://fastapi.tiangolo.com/deployment/docker/
- Python asynchronous thread offloading: https://docs.python.org/3.12/library/asyncio-task.html#asyncio.to_thread
- Redis describes itself as an in-memory store/database/message broker: https://redis.io/docs/latest/get-started/

## User-approved packaging

The lightweight UI belongs inside the backend repository and deployment: a single monolith. A separately running guest process is not required for the default product. Tests must distinguish a simulated offline device/router and transport fault injection from an independently powered physical device; do not claim a real external device was tested.
