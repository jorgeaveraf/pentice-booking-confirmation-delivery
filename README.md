# Booking Confirmation Delivery

A booking API that saves the confirmation before delivery, waits when the guest is known to be offline, and keeps one visible guest copy when the reply is lost.

**Python 3.12 · FastAPI · one Docker service · no database · no real messages sent**

## Verified at 200,000 distinct bookings

| Created through HTTP | Durable guest copies | Sender ACKs | Duplicate identities | Transport errors |
| ---: | ---: | ---: | ---: | ---: |
| **200,000** | **200,000** | **200,000** | **0** | **0** |

**631.2 seconds end-to-end**, including recipient verification, on a **1-CPU / 1-GiB server profile** with 64 concurrent clients. This recorded control run predates the offline-pause refinement. It accepted every new booking with HTTP 201 and needed no replay or reconciliation. After a forced process stop, an independent scan again verified all 200,000 persisted identities and their lookups. **52 tests** and real Chromium desktop/mobile workflows also pass.

![Measured cost of a delivery attempt with a 200,000-record backlog](docs/benchmark.svg)

The chart compares a sampled state transition: **6,512 ms → 9.12 ms**. It does **not** imply the same multiplier in total HTTP throughput. Workload definitions, resource caps, the earlier driver failures and aggregate evidence are in [SCALING.md](docs/SCALING.md) and [optimized-results.json](docs/optimized-results.json).

**Offline backlog regression:** a separate run created all **200,000 bookings while the guest was offline**. Every record had **0 attempts**, all remained parked, and the counters stayed frozen during the additional observation window. Reconnecting delivered all 200,000 unique guest copies and ACKs, with zero transport errors. A forced restart preserved them all. [Recorded evidence](docs/offline-results.json).


## HOW TO RUN

Prerequisite: Docker with Compose, running. From this repository:

```sh
docker compose up --build -d --wait
```

Open **[localhost:8000](http://localhost:8000)**. The API, guest simulator and frontend are ready together. No Python installation, environment file, credentials, migration command or frontend build is needed. The first build downloads dependencies. A named volume preserves state.

If the port is occupied: `PORT=8080 docker compose up --build -d --wait`.

![The booking desk: a reservation beside the guest's saved confirmation](docs/demo-desktop.png)

### Choose what to test

The selector explains each scenario **before** anything is created. Selecting an option does not send a booking.

1. **Standard:** use the prefilled details and click **Send confirmation**. The received guest copy appears alongside Saved → Delivered → Confirmed progress.
2. **Guest offline:** select it, then click **Save with guest offline**. The booking waits with zero attempts. **Reconnect the guest** resumes that same booking.
3. **Lost reply:** select it, then click **Send with a lost reply**. The guest receives one copy; an automatic retry recovers the missing delivery acknowledgement without another inbox item.

Completion appears in a six-second bottom-right toast and remains visible in the saved confirmation/progress. **New booking** prepares a fresh form; it does not submit another reservation. The next explicit send creates it.

**Delivery activity** merges booking status, attempts and guest-copy count into one row per booking. **Review** opens a detail panel with actual event times and contextual connection controls. The confirmation code opens the booking lookup dialog.

**New session** resets this browser's demo counters and working view, including when a delivery is waiting. It does not delete bookings, cancel pending deliveries, reset their identities or clear the guest inbox. **Saved history** retains them, and a waiting historical delivery can be reconnected in its Review panel. The local session survives ordinary page reloads. Server persistence remains the source of truth; browser session metadata is only presentation state.

Service connection and guest availability are separate. A backend outage preserves the draft, disables sending and spaces connection checks up to15seconds apart. CSS/JS URLs include a content-derived revision, so ordinary reloads do not mix old assets with new HTML.

### Verification commands

| Command | What it actually checks |
| --- | --- |
| `./scripts/check.sh` | Unit/integration tests, restart recovery, lost reply, and a real Chromium walkthrough in desktop/mobile sizes. |
| `./scripts/load_check.sh` | Isolated seeded-backlog probe and mixed HTTP workload. The probe samples durable transitions; removing queue entries is not bulk delivery. |
| `./scripts/scale_check.sh` | Creates 200,000 **distinct** bookings over HTTP, waits for their durable guest copies and ACKs, scans identities for duplicates, then force-stops/restarts the server and verifies persisted results again. |
| `OFFLINE_FIRST=1 ./scripts/scale_check.sh` | Creates the backlog with the guest offline, checks every booking has zero attempts, checks the counter remains frozen, reconnects the guest and runs the same delivery/restart checks. |

Load checks are optional and can take several minutes. They use separate Compose projects, resource limits and volumes, then clean those test environments; the ordinary demo is preserved. `SCALE_COUNT=1000 ./scripts/scale_check.sh` is a smaller smoke run, not evidence of the 200,000-record target. Details and measured hardware limits live in [SCALING.md](docs/SCALING.md).

**API:** `POST /bookings` with `{"reservationId":"R123","guest":"guest@example.test"}`; `GET /{code}` resolves the received code. Creation returns 201, identical replay 200, and conflicting reuse 409. The code is absent from creation responses and headers. Interactive contract: **[localhost:8000/docs](http://localhost:8000/docs)**.

Stop with `docker compose down`. Volumes remain. **`docker compose down --volumes` deletes the demo's persisted state** and is never a normal startup step.

For optional Python development: `uv sync --frozen`, `uv run pytest -q`, `uv run uvicorn app.main:app --port 8000`. Docker remains the primary supported path; native Windows Python is unsupported because the ownership guard uses POSIX locks. Linux containers support the Docker path.

## Why the store changed

The first implementation was correct on small inventories. Its full-file snapshots made one transition cost seconds at 200,000 records. The replacement writes only changed records, keeps identity/code indexes in memory, and groups concurrent writes under a shared filesystem sync. Each caller still waits for its own committed group.

```mermaid
flowchart LR
    A[POST booking] --> B[Stable identity + unique code]
    B --> C[Sender journal: append and fsync]
    C --> D[Native async priority queue]
    D --> E[Local HTTP guest simulator]
    E --> F[Guest journal: save once and fsync]
    F --> G[Correlated acknowledgement]
    G --> H[Sender journal: mark acknowledged]
    E -. offline or reply lost .-> D
```

The API and guest are modules of **one monolith**, not separate production services. Delivery workers are bounded coroutines inside the one owning process. UI summaries are paginated and use counters; opening the page does not copy 200,000 records into the browser.

## ASSUMPTIONS

- **Reservation identity:** `reservationId` is the business key. A repeated normalized contact returns the existing delivery; different contact data returns 409. Contacts are trimmed/lowercased, reservation IDs are case-sensitive.
- **Code:** five uppercase letters/digits, collision-checked against the retained inventory and codes reserved by concurrent requests. It is a lookup value, not the idempotency key.
- **Out-of-band:** a separate worker HTTP request delivers to a fixed local simulator. Guest addresses are labels, never callback URLs or email destinations.
- **Durability boundary:** an append is acknowledged/applied only after its group's flush/fsync. Sender and receiver have separate checksummed, sequenced JSONL journals. A valid guest reply follows its durable inbox commit; the sender then persists its ACK state.
- **One visible effect:** packets can repeat. The stable delivery ID deduplicates the receiver inbox. No exactly-once packet reception or arbitrary external side-effect guarantee is claimed.
- **Recovery:** streaming replay restores indexes and pending work. Only an unterminated final journal tail can be discarded as uncommitted; invalid complete entries fail closed. Write/apply failures poison the store instead of serving stale state. First-version snapshot files migrate automatically, preserving IDs/codes and the original files.
- **Ownership:** one Uvicorn process owns the data directory, enforced by a lock. Several asynchronous delivery workers do not mean several file-owning processes. No horizontal scaling guarantee.
- **Eventual availability:** the server, storage and guest must eventually work and a reply must eventually arrive. Known guest unavailability parks pending work without new HTTP attempts or journal writes. One shared eligibility check runs at most every 5 seconds; an explicit online change wakes work immediately. Unknown transport failures or lost replies still retry from 1 second to a capped 30 seconds, without a maximum attempt count. A real provider would need its own trustworthy availability signal; this demo knows the simulator's state directly.
- **Scope:** synthetic local data only. Compose binds the service to localhost. Demo controls, confirmation lookup and summary endpoints intentionally have no production authentication.

## NOT BUILT

Real messaging providers, independent physical-device testing, authentication, encryption at rest, multi-tenant guest accounts, distributed ownership, horizontal scaling, journal compaction/checkpoints, automatic backups, retention policy, cloud deployment and production telemetry. Journals grow with history; compaction is a deliberate follow-up, not a hidden background service.

Tests cover process termination/restart, cancellation and injected filesystem/transport faults. They are not a certification of arbitrary hardware power-cut behavior, unlimited sustained load, every CPU architecture or production readiness. Read [acceptance evidence](docs/ACCEPTANCE.md) for exact boundaries.

## AI LOG

The detailed `AI_LOG.md` remains **local and ignored pending Jorge's review**. An earlier preparation version remains in local history; no history was rewritten. Include the approved log before external submission. CES, Jorge's existing continuity framework, is embedded as development knowledge and is not required to run the app.

## TIME SPENT

[TIMELOG.md](TIMELOG.md) records measured intervals separately from earlier untimed preparation. Planning, AI assistance, debugging, verification and documentation all count toward the four-hour cap. No remote, public publication or branch promotion has been performed.

[Visual and usability review](docs/UX_REVIEW.md) · [Architecture](docs/ARCHITECTURE.md) · [Acceptance](docs/ACCEPTANCE.md) · [Load methodology](docs/SCALING.md) · [Delivery scope](docs/DELIVERY_PLAN.md)
