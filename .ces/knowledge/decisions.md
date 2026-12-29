# Decisions

- User-approved monolith: same FastAPI application, repository, image and default Compose service for API, simulator and lightweight UI.
- DevOps First: one Docker Compose command builds and starts the complete stack. Python/uv are optional development tools, never evaluator launch prerequisites.
- No databases or real delivery services. One owning POSIX process, durable sender and receiver JSON snapshots, native asynchronous priority queue.
- Request idempotency uses reservationId plus normalized guest; payload conflicts return409. Random five-character uppercase codes are lookup values, not idempotency keys.
- Delivery idempotency uses a persisted deliveryId and receiver inbox deduplication. Validated response ACK follows durable receiver commit. Indefinite retries have a bounded interval, not a maximum count.
- Python3.12, FastAPI, Pydantic2, Uvicorn and HTTPX; uv.lock fixes versions. pytest/pytest-asyncio cover unit/integration; real Docker restarts and Chromium cover E2E.
- Original frontend reuses interaction principles from Jorge's existing products: hierarchy, spacing, accessible controls and visible operational state; no other product runtime/assets are required.
- AI_LOG.md remains local and ignored until Jorge approves its inclusion. Earlier preparation commits were not rewritten. No remote/publication or branch merges were authorized in this implementation turn.

## Evidence

- `AGENTS.md`
- `README.md`
- `pyproject.toml`
- `uv.lock`
- `docs/ARCHITECTURE.md`

## Scale optimization and UI correction

- Replace O(N) full-state snapshots per mutation with indexed records and sequenced/checksummed append-only journals. Group concurrent fsyncs without acknowledging before durability. Keep the no-database/single-owner constraints.
- Bound delivery concurrency to32 coroutines inside one Uvicorn process; do not use multiple file-owning server workers.
- Measure200k distinct HTTP creations through actual guest persistence and ACK, independently scan identities and verify after forced termination/restart. Keep seeded operation probes separate from full end-to-end measurements.
- Preserve raw benchmark transport failures and reconcile by reservation identity. Client idle expiry is shorter than server expiry; do not pretend a recovered wire error was a zero-error run.
- Replace the generic dashboard with a prefilled booking/guest-copy workbench and guided scenario. README performance figures must be generated from verified measurements, with explicit workload/resource limits.

## Known availability and service connection

- Do not consume delivery attempts while the local guest is known offline. Park pending identities, preserve historic counters and resume on the online signal or one shared fallback eligibility check. Do not disable retries for unknown failures or lost ACKs.
- Keep guest availability distinct from backend reachability. Backend outage disables mutations and spaces connection checks while preserving the draft. Validate by stopping the actual isolated container, not only intercepting browser traffic.
