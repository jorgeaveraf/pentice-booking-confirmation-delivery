# Booking Confirmation Delivery

A small reliability lab: accept a booking, persist a unique confirmation, and deliver it to a simulated guest — even when the guest is offline or an acknowledgement is lost.

**One FastAPI monolith. Native asynchronous queue. Durable JSON snapshots. No database or external messaging service.**

## HOW TO RUN

Prerequisite: Docker with Compose, running. From the repository root:

```sh
docker compose up --build -d --wait
```

Open **http://localhost:8000** for the demo or **http://localhost:8000/docs** for the interactive API. That is the entire setup: no Python installation, environment file, migrations, credentials or separate frontend build. The first build downloads dependencies; later starts reuse the image. A named volume preserves confirmations across restarts.

If port 8000 is occupied: `PORT=8080 docker compose up --build -d --wait`, then open localhost:8080. This optional override does not change the internal simulated delivery route.

### A useful two-minute demo

1. Turn **Guest is online** off and create the prefilled synthetic booking.
2. Watch attempts increase while the sender remains pending and the guest inbox stays empty.
3. Arm **Lose next ACK**, then bring the guest online.
4. The guest persists one inbox entry. The first acknowledgement is lost, so the sender retries the same delivery and eventually shows **ACKED**, without another inbox item.
5. Click the received code to look up the booking (or enter it in the lookup form). Reposting the same reservation is safe; changing its guest produces a conflict.

The default retry schedule is 1, 2, 4, 8, 16, then 30 seconds between attempts. There is no maximum attempt count. The simulator represents one logical guest device and its inbox; guest addresses are synthetic labels, never delivery destinations.

### Verification

Run the complete check suite using only Docker and a POSIX shell:

```sh
./scripts/check.sh
```

It builds separate test images, runs unit/integration tests, restarts the actual API container with pending work, loses an ACK, restarts again, and drives Chromium through the rendered UI. It checks desktop/mobile overflow, core text contrast and JavaScript errors, and saves screenshots in `artifacts/`. Its unique Compose project and volume are removed afterward; normal demo data is preserved. The check port defaults to 18080; override with `CHECK_PORT=18081` if needed. Browser images are downloaded only for checks, never for the normal application.

For local Python development, optionally install Python 3.12 and uv, then run `uv sync --frozen`, `uv run pytest -q` and `uv run uvicorn app.main:app --port 8000`. Docker remains the primary supported path. Native Windows Python is not supported because the file ownership guard uses POSIX locking; Docker on Windows uses Linux containers.

Stop with `docker compose down`. This preserves the volume. **`docker compose down --volumes` permanently removes this demo's bookings and inbox**; it is never required for normal startup.

### API contract

| Endpoint | Behavior |
| --- | --- |
| `POST /bookings` | `{ "reservationId": "R123", "guest": "guest@example.test" }`; returns 201 for new or 200 for identical replay, with reservation/delivery identity and status. **No confirmation code in response or headers.** |
| `GET /{code}` | Booking details for a five-character code; 404 if unknown. Lookup also accepts lowercase input. |
| `GET /health` | Readiness of the running dispatcher and in-memory storage health. |
| `GET /demo/state` | Observable sender status and the simulated guest's persisted inbox. Codes appear in the guest inbox, not sender records. |
| `PATCH /demo/guest` | Synthetic controls: `online` and `dropNextAck` booleans. |
| `POST /internal/guest/deliver` | Fixed loopback HTTP delivery protocol; a correlated ACK is returned only after the guest snapshot is committed. |

### Measured load limits

A separate run completed **200,000 mixed HTTP requests with 32 concurrent clients and zero unexpected errors**. That workload uses one booking and idempotent replays, not 200,000 new inserts. A seeded backlog of **200,000 records** recovered without missing queue identities, but sampled delivery transitions took **5.63–7.05 seconds each**, with about **586 MiB peak process RSS** under the test profile. Whole-snapshot persistence is the bottleneck; high-volume delivery processing is **not approved** by this result.

[Measured results, methodology and limits](docs/LOAD_TESTS.md). Run `./scripts/load_check.sh` for the isolated, resource-capped load characterization. It is intentionally separate from functional checks and can take several minutes.

## ASSUMPTIONS

- **Identity:** `reservationId` is the stable business key. An identical normalized contact returns the existing delivery. A conflicting contact returns 409. Contacts are trimmed and lowercased; reservation IDs are case sensitive.
- **Out-of-band:** creation persists the booking plus pending delivery before returning. A worker makes a separate HTTP request to the local simulated receiver. It never sends real email, push or customer data.
- **Acknowledgement:** a successful HTTP response contains the matching delivery ID, reservation ID and positive acknowledgement, after the guest has persisted its inbox. Offline and lost-ACK simulation return a failure; malformed or mismatched ACKs remain pending.
- **Observable idempotency:** packets can arrive repeatedly. The durable guest inbox, keyed by the stable delivery ID, produces one visible confirmation. This is not a claim of exactly-once network reception or atomicity with an arbitrary external side effect.
- **Persistence:** bookings/outbox share one snapshot; the guest inbox/dedup record share another. Each file is validated, written to a temporary file, fsynced, atomically replaced and its directory fsynced. Blocking filesystem work runs off the event loop. No database, Redis or external queue.
- **Ownership:** one owning process/Uvicorn worker, enforced by a data-directory lock. No horizontal scaling. Codes and delivery identities remain unique within the retained inventory; a random-code collision regenerates the candidate under the write lock.
- **Recovery:** pending deliveries rebuild the native priority queue on startup. Receiver deduplication survives restart. A corrupt/incomplete snapshot pair fails startup; a failed or uncertain write fails storage closed until recovery/restart, rather than risking stale identities. Retain/restore both snapshots together. There is no automatic backup repair tool.
- **Eventual availability:** delivery requires the server/guest to become available, storage to remain intact, and an ACK eventually to reach the sender. Permanently offline devices cannot be forced to receive.
- **Demo exposure:** bound to localhost by Compose. Demo controls and lookup intentionally have no production authentication; use synthetic data only and do not expose this service publicly.

## NOT BUILT

Real messaging providers, independent physical-device testing, authentication, encryption at rest, rate limiting, multi-tenant guest accounts, distributed ownership, a database, horizontal scaling, production telemetry and cloud deployment. Retrying scans and snapshot writes favor clarity over large-inventory performance. No claim of power-cut testing or exhaustive crash-point fault coverage: tested recovery uses actual container restarts, file faults and receiver deduplication.

The frontend is intentionally plain HTML/CSS/JavaScript served by FastAPI. It reuses familiar interaction principles — hierarchy, spacing, accessible controls and visible state — with original code and neutral challenge branding. It has no runtime dependency on another product or CES.

## AI LOG

AI assisted with contract/design, backend and test implementation, and an independently reviewed frontend work package. The engineering focus was stable identities, the ACK-loss window, durable recovery, and executable evidence rather than extra infrastructure.

The detailed `AI_LOG.md` is deliberately **local and ignored pending Jorge's review**. Its new entries will be committed only after approval. An earlier preparation version exists in local Git history; stopping tracking does not erase earlier commits. Before external submission, finish that review and include the approved record. No remote is configured and nothing has been published.

## TIME SPENT

See [TIMELOG.md](TIMELOG.md) for measured intervals, unmeasured earlier preparation and the four-hour maximum. AI-assisted work, tests, debugging and documentation count. Build/download waits within the recorded implementation interval are included conservatively; this is not a claim that the implementation was written unaided.

[Architecture and tradeoffs](docs/ARCHITECTURE.md) · [Acceptance and evidence](docs/ACCEPTANCE.md) · [Delivery scope](docs/DELIVERY_PLAN.md)
