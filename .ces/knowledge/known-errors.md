# Known errors and recovery

- Resolved during real Docker verification: Playwright's driver in Python slim could not load libatomic.so.1. The optional browser dependency stage installs libatomic1 before Playwright installs Chromium dependencies. Application runtime does not carry browser dependencies.
- Expected operational failure, not silent repair: corrupt/missing snapshots fail startup. Restore the retained sender/receiver pair before restarting. A write failure after atomic replacement has uncertain acknowledgement; storage fails closed rather than risk stale memory/code reuse.
- Runtime is single-process POSIX. Native Windows Python is unsupported; Docker uses Linux containers. No independent Windows/AMD64 execution claim is made by the current Mac ARM64 check.
- Deliberately simulated offline and lost acknowledgements are tested scenarios, not production incidents. Default demo data is isolated from verification data.

## Evidence

- `Dockerfile`
- `app/storage.py`
- `app/main.py`
- `tests/test_integration.py`
- `scripts/check.sh`

## Confirmed scale limitation

The measured 200,000-record backlog retains all queue identities, but real Dispatcher/store transition samples take 5.63–7.05 seconds and peak process RSS is about 586 MiB in the resource-capped benchmark. Full-inventory reads/deep copies/validation/snapshot writes are the bottleneck, not heap queue capacity. The 200,000-request HTTP test used one booking and 32 clients; it does not validate 200,000 new inserts or HTTP performance against a large inventory. See docs/LOAD_TESTS.md and docs/load-results.json. No incremental journal/index redesign has been implemented.
