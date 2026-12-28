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
