# Booking Confirmation Delivery

> **Second-stage extension:** this `change-1` branch adds versioned Email/SMS contacts and a private prepare/acknowledge/publish protocol. [Five-line approach, demo and boundaries](docs/defense/CHANGE_1.md) · [Code review](docs/defense/CODE_REVIEW.md) · [One-page system design](docs/defense/SYSTEM_DESIGN.pdf). The 200k measurements below describe the original submission, not a rerun of this extension.

**A booking is not finished when the API says “saved.” It is finished when the guest has their confirmation—and a lost reply must not create a second copy.**

This challenge asks for a booking API, a short confirmation code and reliable delivery without a database. I built a runnable demonstration of the difficult part: preserving the booking, recovering interrupted delivery and proving what the guest actually received.

The booking desk puts the sender and guest side by side. Start with a successful delivery, then try an offline guest or a lost acknowledgement. The outcome is visible without reading a log or understanding a queue.

![Booking desk with a saved guest confirmation and delivery activity](docs/demo-desktop.png)

**One command to run. One guest copy despite retries. Verified with 200,000 distinct bookings.**

## HOW TO RUN

With Docker and Compose installed, run from the repository:

```sh
docker compose up --build -d --wait
```

Open **[localhost:8000](http://localhost:8000)**. API, booking desk and simulated guest run together in one service. No Python installation, credentials, frontend build or external messaging account is needed.

1. Keep **Standard** selected and send the prefilled booking.
2. See the guest's saved confirmation and its lookup code.
3. Choose **Guest offline** or **Lost reply**, read the expected outcome and send a new booking. Selecting a scenario alone creates nothing.

The demo sends no real email. Saved data survives container restarts in a named volume. **New session** clears the desk's counters, not the delivery history or pending work. Explore the API at [/docs](http://localhost:8000/docs).

## THE STACK—AND THE REASONS

| Choice | Why it belongs here |
| --- | --- |
| **Python 3.12 + FastAPI + Pydantic** | An asynchronous API with explicit request validation and an inspectable OpenAPI contract. |
| **Native `asyncio.PriorityQueue` + 32 delivery coroutines** | Schedule due work and bound concurrent delivery without adding a broker to a challenge that prohibits databases. |
| **File-backed append-only journals + memory indexes** | Persist committed changes incrementally; look up identities without scanning or rewriting the entire booking inventory. |
| **HTTPX + a local guest simulator** | Exercise actual HTTP delivery, lost replies and durable receiver deduplication without contacting real guests. |
| **Embedded HTML, CSS and JavaScript** | A usable product surface in the same FastAPI app, repository and container. No separate frontend stack to operate. |
| **Docker Compose + locked dependencies** | Give the evaluator the same one-command startup used for verification. |

### A queue is scheduling; the journal is durability

The native queue decides **when** to attempt delivery. The persisted outbox decides **what still needs delivering**. After a restart, pending work is reconstructed from committed records. A known-offline guest parks work without incrementing attempts; reconnection wakes it. Unknown failures and lost replies retry with a capped delay until a valid acknowledgement arrives.

The first storage design rewrote complete snapshots. Load testing exposed its cost, so it was replaced with sequenced, checksummed journal appends and grouped durable commits. Memory indexes accelerate lookup; they do not replace persisted state. One process owns the data directory.

### Idempotency is an identity contract, not a random code

| Boundary | Identity and behavior |
| --- | --- |
| **Booking creation** | `reservationId` is stable. Same ID and normalized guest returns the existing booking; different guest data returns **409 Conflict**. |
| **Delivery** | Keep a stable `deliveryId`, privately stage the current contact version, seal its acknowledgement, then publish one inbox item. |
| **Lost acknowledgement** | A lost preparation reply leaves the contact changeable and creates no visible copy. After sealing, publication retries reuse the same identity and cannot add a second inbox item. |

The five-character confirmation code is a **lookup handle**, not the idempotency key. Creation returns booking identity and status; the desk exposes the code from the guest's persisted inbox. `GET /{code}` retrieves the existing booking.

## ASSUMPTIONS

- Creation replays are immutable; this extension changes contacts only through an explicit versioned update before acknowledgement.
- The local guest is a cooperating receiver with durable deduplication. At-least-once transport produces one observable inbox item in this protocol; this is not exactly-once network delivery.
- A matching preparation acknowledgement seals the contact; a publication receipt completes delivery. Missing replies leave recoverable work, never a new delivery identity.
- File storage has one owning API process. Asynchronous concurrency is supported; distributed ownership is outside this design.
- Simulator availability is a demo signal, not a claim that a real person's online status can be detected.

## NOT BUILT

Real email/push integrations, authentication, multi-tenant access, distributed workers, horizontal scaling, journal compaction, retention, automatic backups and cloud deployment. These are deliberate boundaries: demonstrate the delivery contract and its failure recovery before adding operational services.

## AI LOG

I developed this with **Panky, my AI coding partner**, using Advanced Voice Mode for direction and review, followed by autonomous implementation and verification. I set the constraints, challenged the measurements and reviewed the product; the agent generated and revised code, tests and documentation. CES, my existing continuity framework, kept project decisions available across iterations; it was not created for this challenge.

[AI_LOG.md](AI_LOG.md) records the questions, agent contributions and review cycles that shaped the result.

## TIME SPENT

The original-submission subtotal below is separate from [second-stage implementation and packaging time](docs/defense/TIMELOG.md).

**2h 39m 12s recorded across active work intervals**, including AI-assisted development, builds, tests, benchmarks and documentation. [TIMELOG.md](TIMELOG.md) connects that time to the decisions and outcomes. Initial briefing and some setup were untimed and are additional; the recorded subtotal excludes that untimed preparation.

## THE DIFFERENTIATOR: EASY TO EVALUATE, HARD TO BREAK

### Frontend: make reliability understandable

The UI applies three product standards: **Lazy User First, At a Glance and Non-Tech User Friendly**.

- **Start without setup.** Prefilled details, explained scenarios and one explicit send action. No mystery button creating bookings in the background.
- **See what actually happened.** Saved → Delivered → Confirmed distinguishes sender state from the guest's copy. A lost reply is visibly different from an undelivered confirmation.
- **Recover without losing your place.** Clear outage feedback preserves the draft; received codes can be copied or found from history; lookup reuses the existing receipt. A new session preserves durable work.

The result is a demonstration an evaluator can operate, not a dashboard they have to decipher. The interface follows Pentice's visual identity rather than inventing a generic admin theme. [UI acceptance and browser checks](docs/ACCEPTANCE.md).

### Backend: prove distinct work, not repeated requests

| Verified workload | New bookings | Unique guest copies | Sender acknowledgements | Pending / transport errors | Total elapsed |
| --- | ---: | ---: | ---: | ---: | ---: |
| Guest online | 200,000 | 200,000 | 200,000 | 0 / 0 | **631.2 s** |
| Guest offline, then reconnected | 200,000 | 200,000 | 200,000 | 0 / 0 | **633.2 s** |

These were actual HTTP workloads with **64 concurrent clients**, a **1-CPU / 1-GiB server** and a **1-CPU / 512-MiB generator**, on a shared Mac ARM64 host running Linux containers. Both runs verified all identities after a forced process stop and restart. The offline run recorded **zero delivery attempts while the guest was unavailable**, then delivered and acknowledged the entire backlog.

![Historical sampled transition latency before and after incremental persistence](docs/benchmark.svg)

At a seeded 200,000-record backlog, a sampled storage transition fell from **6,511.88 ms to 9.12 ms**. That comparison measures one transition, not a whole-system throughput multiplier. The complete online workload above includes delivery, drain and verification—not just request admission.

**What this demonstrates:** I use AI to accelerate execution, then hold the result to a product and engineering standard: understandable interaction, explicit failure semantics and measured behavior under pressure. The differentiator is the combination of a usable demo and evidence that its guarantees survive beyond the happy path.

[Reproduce and interpret the scale tests](docs/SCALING.md) · [Online evidence](docs/optimized-results.json) · [Offline evidence](docs/offline-results.json) · [Architecture](docs/ARCHITECTURE.md)
