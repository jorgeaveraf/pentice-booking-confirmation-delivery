# Historical baseline — before optimization

These are the archived full-snapshot measurements from local commit `0a212c4`. They do not describe the current indexed journal implementation. See [SCALING.md](SCALING.md) and [optimized-results.json](optimized-results.json) for current verified results.

# Load characterization — measured results, not a scalability claim

Run on 28 December 2026 using the local Mac ARM64 and Linux ARM64 containers. Normal demo state/localhost:8000 were preserved; all load targets belonged to a separate Compose project. No external services were targeted. Raw logs remain local in ignored artifacts/; aggregate evidence is in [load-results.json](load-results.json).

## HTTP: 200,000 requests

- Concurrency 32; server 1 CPU / 512 MiB; generator 1 CPU / 384 MiB; 600-second issuance deadline; 3-second timeout; no automatic retries. Uvicorn access logs were disabled for this benchmark.
- Exactly 50,000 requests per operation: health, valid-code lookup, repeated idempotent POST against one reservation, and expected unknown-code 404.
- Completed**200,000/200,000** in**267.145seconds**; observed**748.656requests/second**.
- Client request latency:p50**28.573ms**,p95**125.683ms**,p99**208.128ms**,maximum**1110.497ms**.
- 150,000 expected HTTP 200 responses; 50,000 expected 404 responses. Zero transport errors/timeouts, zero unexpected statuses, zero server restarts/OOMs. Post-load verification retained one booking, one guest inbox item and an acknowledged delivery.

This is sustained HTTP handling with a small inventory, **not 200,000 new booking inserts**, not 200,000 simultaneous clients, and not HTTP measured against a 200,000-record inventory. The generator consumed its CPU budget while the server had spare CPU in sampled observations; throughput is the observed whole-harness rate, **not the server's maximum capacity**. Some queue diagnostics overlapped on the shared host; no dedicated-hardware or isolated latency claim is made.

## Queue/backlog: 1,000 → 10,000 → 200,000 records

Fixtures were written directly to represent an existing historical backlog. This bypasses HTTP ingestion explicitly. The actual JsonStore validators/writes, Bookings repository, Dispatcher recovery and native priority queue are exercised. Transport is a local HTTPX offline/ACK stub. File cache was not flushed.

| Persisted records | Snapshot reload | Queue reconstruction | Sample attempts/second | Process peak RSS |
| --- | --- | --- | --- | --- |
| 1,000 | 0.005s | 0.003s | 33.486 | 45.0MiB |
| 10,000 | 0.046s | 0.035s | 4.098 | 68.2MiB |
| 200,000 | 1.102s | 0.654s | 0.154 | 585.6MiB |

For each size, three actual offline attempts and one valid ACK transition ran against the full inventory. The three 200,000-record attempts took**5.63–7.05seconds each**. The ACK commit took**6.69seconds**. These are small diagnostic samples, not statistically established sustained-delivery throughput.

At 200,000 records:

- Snapshot size**54,400,120bytes**. All 200,000 entries reconstructed and later removed from the native queue with 200,000 unique identities and no missing entries.
- Native queue removal took**0.241seconds**; this only measures removing scheduling entries, **not delivery of200,000 confirmations**.
- After the processing sample, all 200,000 sender records remained: 199,999 pending and 1 acknowledged. No bulk delivery completion is claimed.
- Additional 512 MiB-capped diagnostic completed with no OOM kill: one offline attempt**10.34seconds**, ACK commit**9.06seconds**. RSS and cgroup memory limits are distinct accounting metrics; this is not a no-swap or maximum-memory certification.

## Engineering conclusion

The native queue can hold/recover the requested cardinality. **The bottleneck is the whole-inventory lookup, deep copying, model validation and atomic full-snapshot rewriting for individual state transitions.** Their cost grows with inventory size. Functional integrity passed; high-volume processing is not acceptable at the measured speed.

The next design change would be indexed in-memory identity lookup plus a durable append-only change journal/checkpoints, preserving single ownership, fsync-before-ACK and receiver deduplication. This proposal is **not implemented or benchmarked**. More queue workers alone would not remove the file-store lock/copy/write bottleneck; Redis is not required to solve this within the no-database boundary.

## Reproduce safely

```sh
./scripts/load_check.sh
```

The current script measures the new implementation; reproducing these old figures requires the baseline version in an isolated checkout. Docker and a POSIX shell are sufficient. The script creates an isolated project, caps CPU/memory, runs the seeded backlog characterization and 200,000-request HTTP workload, saves raw logs, and removes its containers/volumes. It can take several minutes. LOAD_PORT overrides the test port 18090. Completion means the diagnostic executed and preserved the tested invariants; it is not a performance-SLO approval.

The extra 512 MiB diagnostic was run with the same queue image and one sample under docker run --memory=512m --cpus=1 --network=none; its receipt is captured in the aggregate JSON. No default no-swap guarantee is inferred.
