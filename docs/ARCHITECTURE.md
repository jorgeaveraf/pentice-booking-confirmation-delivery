# Architecture and guarantees

This document records the original submitted protocol. On `change-1`, [the versioned prepare/seal/publish extension](defense/CHANGE_1.md) supersedes the delivery-boundary sequence below.

One FastAPI application serves the API, a lightweight static booking desk and a synthetic guest. One Uvicorn process owns the data directory; delivery coroutines are bounded within that process. No database, external broker or real messaging provider is used.

## Write only what changed

`app/journal.py` owns a bounded append admission queue and one writer per file. Events are sequence-numbered and CRC32-framed JSON lines. Concurrent events can share a flush/fsync, but their futures resolve and their in-memory effects become visible only after that write commits. Caller cancellation does not cancel accepted commits. Repository identity locks remain held until the commit settles.

`app/domain.py` maintains indexed reservation, delivery and code identity. A booking operation updates one record rather than copying/validating/rewriting the whole inventory. Striped locks bound lock overhead while serializing conflicting mutations; a temporary code reservation prevents simultaneous creators from selecting the same not-yet-committed code. Summary counts and ordered IDs support bounded pages.

The sender journal atomically records each booking's creation together with its pending delivery metadata. Receiver receive events contain both the inbox effect and its delivery identity. CRC is corruption detection, not authentication or encryption.

## Delivery boundary

1. Validate a booking. Repeated identical reservation identity returns the existing result; conflicting data returns409.
2. Persist its record, code and stable delivery ID. Only then enqueue work and return an operation identity, never the confirmation code.
3. A dispatcher coroutine persists attempt metadata and posts the envelope to the fixed local guest endpoint.
4. The guest uses the stable delivery ID to save one inbox item. It returns a correlated positive acknowledgement only after its journal commit; repeats return another ACK without another inbox item.
5. The sender validates that ACK and persists its acknowledged state. Missing/invalid replies leave pending work; retry delay is capped, retry count is not.

The simulator exposes a trustworthy local availability predicate. When it is known offline, the dispatcher parks delivery identities before persisting an attempt or making HTTP calls. One shared watcher checks eligibility at most every five seconds; the durable online control signals immediate resumption. Startup reconstructs the parked set from the persisted pending records and availability flag. Unknown network failures while eligibility is online retain the indefinite retry policy. This is not inferred availability for an arbitrary external messaging provider. An attempt already in flight when availability changes may still settle.

Transport attempts can repeat. Exactly one persisted inbox effect is the tested interpretation of no duplicate confirmation. No exactly-once packet reception or arbitrary external side-effect atomicity is promised.

## Startup, termination and file migration

A POSIX ownership lock rejects another file owner. Streaming replay validates sequence/CRC and each affected record, restores indexes, and reconstructs pending work. A final unterminated line can be truncated as an uncommitted tail; invalid complete records fail closed. Failed/uncertain writes poison the live journal so callers cannot use stale indexes.

`app/migration.py` automatically imports first-version snapshots. Original files remain unchanged. A fsynced migration marker prevents serving partially imported data; an interrupted import is redone only before any new-format HTTP service is admitted. New journals become authoritative after migration. This is not a continuous backup system.

Shutdown first stops delivery coroutines, then drains accepted journal writes. Forced process termination can lose unacknowledged work, which clients/dispatchers resolve using retained identities; acknowledged state is never deliberately discarded. Hardware durability still depends on the filesystem honoring fsync.

## Bounded UI and deployment

`GET /demo/state` returns at most1000 records per page, defaults to50, and returns aggregate counters without scanning the inventory. A focused reservation is an indexed lookup. The booking desk uses those APIs and preserves the displayed booking reference until a deliberate new-booking preparation. A single activity table combines status, attempt count and guest-copy count; raw delivery identity and event times appear in the Review inspector. Browser-owned session metadata is kept in localStorage, while the authoritative reservations and inbox remain server-side. New session clears only the local counter/view scope, preserving pending delivery and history.

The backend connection has its own state, separate from guest availability. Failed UI polls back off to 2, 4, 8 and 15 seconds, preserve the input draft and last observed records, and disable mutations until a successful poll. These eligibility/connection checks do not increment delivery attempts.

One Docker Compose command builds/starts the production image. Browser and test dependencies are separate image stages. Default Compose binds localhost and retains a named volume. Tests use separate project names/volumes and resource caps.

## Known tradeoffs

- Indexes and retained records still consume memory proportional to inventory. This is a single-process file-backed challenge implementation, not a distributed service.
- Journals grow with history. Compaction/checkpoints, automated backups and retention are not implemented.
- Replay is sequential and includes integrity validation. The comparable200k probe replays more slowly than the original flat snapshot, while individual updates are dramatically cheaper.
- Eventual delivery presupposes available storage/server/guest and an eventual valid ACK. No finite server can guarantee unbounded arrival rates or permanently offline receivers.
- Load results describe the measured workload/resources only. See SCALING.md and the aggregate data, not a generic unlimited-scale claim.

## Coherent frontend updates

The root HTML response embeds one content-derived revision in both CSS and JavaScript URLs. The revision changes if either file changes, so an already warmed browser cannot combine fresh HTML with the previous unversioned assets. HTML and static responses additionally use `Cache-Control: no-store` for this local demo. This policy is deliberately scoped to document/static delivery, not middleware on the booking/queue path. The real persisted reservation state is unaffected.
