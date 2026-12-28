# Architecture

Status: **design only**. The planned FastAPI monolith serves the booking API, embedded UI, and local simulated guest. A single API process owns a file-backed booking, code-index, and outbox snapshot; the guest has a separate persisted inbox and deduplication snapshot. Pending deliveries are reconstructed from the outbox after restart. Transport retries continue until a valid ACK; receiver deduplication is intended to produce one visible inbox item.

## Evidence

- `README.md`
- `docs/ARCHITECTURE.md`
