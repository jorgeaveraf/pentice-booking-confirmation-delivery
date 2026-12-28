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
