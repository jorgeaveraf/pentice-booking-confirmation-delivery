# Architecture

Implemented: one FastAPI monolith serving the API, original static UI and simulated guest. Docker Compose starts one default service and a named volume. Runtime dependencies are locked; optional test/browser image stages are separate from the application.

The sender's booking/outbox snapshot and receiver's inbox/dedup snapshot use thread-offloaded atomic JSON writes, file/directory fsync and asynchronous locks. A POSIX data-directory ownership lock rejects a second process. Failed/uncertain writes poison the store until recovery; missing/corrupt paired state fails startup. Cancellation cannot release a write lock while its disk thread runs, or leave accepted work unscheduled.

A native priority queue rebuilds pending deliveries at startup. Fixed loopback HTTP delivery uses a stable delivery identity. The receiver commits its deduplicated inbox before a correlated positive JSON acknowledgement; offline/lost-ACK simulation returns 503. Retry delay increases to a cap, with no attempt-count limit. Exactly one observable inbox item is supported, not exactly-once packets or arbitrary external effects.

## Evidence

- `app/storage.py`
- `app/domain.py`
- `app/dispatcher.py`
- `app/main.py`
- `Dockerfile`
- `compose.yaml`
- `tests/`
- `scripts/check.sh`
