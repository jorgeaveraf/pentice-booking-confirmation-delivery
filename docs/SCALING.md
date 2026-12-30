# Scaling evidence

The baseline is recorded in `load-results.json` and the earlier local commit `0a212c4`. The optimized implementation replaces full snapshots with record-level journals and indexes. Raw execution logs remain in ignored `artifacts/`; the aggregate control result and runtime-source hashes are in `optimized-results.json`.

## Comparable queue probe

Both probes use one CPU and a 1.5 GiB container cap, 200,000 preseeded sender records, three sequential offline-attempt samples and one ACK transition. Transport is stubbed for this operation-cost probe. It is not the full delivery run.

| Measurement | Full-snapshot baseline | Indexed journal |
| --- | ---: | ---: |
| Mean sampled attempt | 6,511.88 ms | 9.12 ms |
| ACK commit | 6,692.37 ms | 9.95 ms |
| Process peak RSS | 585.6 MiB | 243.2 MiB |
| File replay | 1.10 s | 2.30 s |
| Queue reconstruction | 0.65 s | 0.35 s |

The operation became dramatically cheaper, but replay now performs checksum/sequence verification and is slower in this probe. Filesystem cache was not flushed. These are small diagnostic samples on a shared local host, not statistical confidence bounds or a guaranteed throughput multiplier.

## Full HTTP delivery run

This is a separate workload: distinct booking IDs are created through the actual HTTP API. The simulator receives each through loopback HTTP, persists it, acknowledges it, and the sender persists that acknowledgement. The driver scans all received records and checks unique reservation IDs, delivery IDs and confirmation codes. It then verifies lookups. Default test profile: one server CPU, 1 GiB server cap, one generator CPU, 512 MiB generator cap, 64 concurrent request workers and 32 asynchronous delivery coroutines.

An initial run reached all 200,000 durable guest copies after four client ReadErrors were independently reconciled by targeted identity lookup and one same-payload replay per missing record. The original strict driver returned failure for those raw wire errors; this result is retained rather than relabeled as a clean run. There were no server restarts or OOMs during creation. A subsequent forced stop/restart preserved the 200,000-booking/inbox totals.

The driver has since been changed to retain exact error/identity samples, use a shorter client idle-connection expiry (2 seconds versus the server's 5-second default), and reconcile ambiguous outcomes explicitly. This avoids claiming that a successful logical result means zero wire errors. Packet-level causality of the original ReadErrors is not asserted. Tests inject uncertainty before and after commit: an existing booking is not posted again; a missing one is replayed once only after identity and health checks.

### Final control result

- **200,000 new HTTP POSTs; 200,000 HTTP 201 responses**. No transport errors, timeouts, unexpected statuses, replays or reconciliations were needed.
- All **200,000 durable guest confirmations** reached **ACKED**, with zero pending. A full paginated scan found 200,000 distinct reservation IDs, delivery IDs and confirmation codes; five sample lookups matched.
- Total creation/delivery/verification time **631.153s**; POST issuance **625.191s**, observed **319.902new bookings/s**. This observed whole-harness rate is not a maximum server capacity claim: the generator used one CPU and the host was shared.
- Client POST latency: p50 **131.296ms**, p95 **595.886ms**, p99 **956.766ms**, maximum **2840.303ms**.
- Application peak resident memory **334.4MiB**. Cgroup peak **527.1MiB**, including memory accounted to the container beyond resident application pages. The configured cap was 1 GiB; this is not a 512 MiB full-load certification.
- A **SIGKILL** and subsequent startup recovered readiness in **11.174s**, including Compose commands/readiness polling. An independent HTTP scan after restart again checked all 200,000 unique identities and five lookups; no records were missing or duplicated.

The source hashes in the aggregate match the measured container's repository/domain/journal/dispatcher/migration code. The final driver supports explicit reconciliation, but all its recovery counters were zero in this control run. The earlier strict-driver failure is still recorded separately; no result was relabeled as a zero-wire-error success.

## Reproduction

```sh
./scripts/check.sh
./scripts/load_check.sh
./scripts/scale_check.sh
```

The first command tests functionality and rendered UI. The second measures a seeded queue and a mixed HTTP workload. The third creates and delivers 200,000 distinct bookings, checks all recipient identities, force-stops the owner, and independently scans persisted results after restart. Each command uses a separate Compose project and cleans only that project's containers/volumes. No real messages are sent.

The default mixed HTTP workload replays one booking; it must never be presented as distinct booking ingestion. The full scale driver distinguishes logical bookings, primary POST attempts, recovered uncertain outcomes, monitor requests, verification pages and lookup checks.

## Known-offline backlog regression (29 December)

`OFFLINE_FIRST=1 ./scripts/scale_check.sh` created 200,000 distinct reservations with the guest explicitly offline. The full booking scan found zero attempts on every record, 200,000 parked identities and no guest inbox effects. A further two-second hold left totals unchanged and a sampled attempt counter at zero. Reconnecting then drained all 200,000 deliveries through real loopback HTTP and durable ACKs; zero raw transport errors, recovery POSTs or duplicate identities. SIGKILL/restart followed by an independent full scan preserved all 200,000.

The run took633.194seconds overall:313.526seconds issuing reservations while offline and315.613seconds draining after resumption; the remaining time includes verification/control work. Its637.905newPOSTs/second is the offline-admission phase, **not** simultaneous create-and-deliver throughput and not a directly comparable replacement for the earlier319.902figure. Both runs use a1CPU/1GiBserver and64concurrentclients on the same shared Mac Docker environment. See [offline-results.json](offline-results.json) for source hashes, raw counters, identities and restart evidence.

The local simulator supplies a trustworthy availability predicate. This does not assert that an arbitrary email provider can detect whether a human recipient is online. Unknown transport failures and missing ACKs still retry.
