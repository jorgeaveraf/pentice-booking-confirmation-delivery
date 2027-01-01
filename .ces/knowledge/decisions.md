# Decisions

- User-approved monolith: same FastAPI application, repository, image and default Compose service for API, simulator and lightweight UI.
- DevOps First: one Docker Compose command builds and starts the complete stack. Python/uv are optional development tools, never evaluator launch prerequisites.
- No databases or real delivery services. One owning POSIX process, durable sender and receiver JSON snapshots, native asynchronous priority queue.
- Request idempotency uses reservationId plus normalized guest; payload conflicts return409. Random five-character uppercase codes are lookup values, not idempotency keys.
- Delivery idempotency uses a persisted deliveryId and receiver inbox deduplication. Validated response ACK follows durable receiver commit. Indefinite retries have a bounded interval, not a maximum count.
- Python3.12, FastAPI, Pydantic2, Uvicorn and HTTPX; uv.lock fixes versions. pytest/pytest-asyncio cover unit/integration; real Docker restarts and Chromium cover E2E.
- Original frontend reuses interaction principles from Jorge's existing products: hierarchy, spacing, accessible controls and visible operational state; no other product runtime/assets are required.
- Jorge approved the final README, TIMELOG and AI log, authorized tracking AI_LOG.md, and requested feature → dev → main promotion with public main/dev branches. Earlier implementation history is preserved.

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

## Explicit demo scenarios and session-scoped activity

- Replacing the ambiguous interrupted-delivery creation button: native radio selection only configures the next example; the one primary form action explicitly creates a booking. Standard, offline and lost-reply cases explain their expected outcomes before execution.
- Completion toast is temporary (six seconds) and emitted once per completed delivery, while durable status/receipt remain visible. New booking only prepares the form; do not create implicitly or advance its reference while still displaying the previous result.
- New session resets browser-owned IDs/counters in localStorage, not the authoritative file-backed repositories. Preserve pending work and all history; old waiting deliveries remain recoverable through Review. Do not call this a backend purge or reset stored identities.
- One paginated activity table merges booking, guest, status, attempts and copy count. Inspector/search dialogs replace nested native disclosures and repeated inbox/history lists.

## Lookup, code visibility and completed-draft editing

- Successful code lookup loads the actual existing record and receiver inbox entry into the existing booking/confirmation container, closes the finder and leaves creation/session counts unchanged. Finder offers recent received codes.
- Confirmation codes are visible/copyable in the guest copy, activity and inspector. `matchReceipts=true` on the demo view performs a bounded indexed join against the actual Guest inbox; it never reads the sender's hidden code for display. Default independent inbox pagination remains unchanged for protocol/scale audits.
- Completed reference/contact fields are editable. Editing detaches the displayed stored record into a draft, preserving the user's typed reference; changing the contact alone chooses a fresh reference. Never mutate a saved reservation identity/contact. Pending fields remain focusable/read-only and cannot resubmit the waiting record.

- Second-stage implementation lives on change-1, preserving original main/dev and walkthrough baseline. Synthetic EMAIL/SMS only; no real delivery provider. The requirement's acknowledgement boundary is a durable version seal after private preparation. Contact changes before that boundary supersede old preparations; changes after it conflict. Publication only follows the seal and cannot duplicate the inbox identity.
