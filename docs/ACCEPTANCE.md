# Acceptance and measured evidence

Verified on 28–29 December 2026 using Python 3.12 on Mac ARM64, Linux ARM64 containers and headless Chromium. No independent AMD64, native Windows, physical guest or real messaging-provider result is claimed.

## Functional checks

**54 unit/integration tests passed in Docker**, plus actual container-restart protocol scenarios and Chromium desktop/mobile E2E. Coverage includes:

- Five-character code uniqueness, forced collisions and concurrent code reservations before group commit.
- Twenty concurrent identical POSTs create one record; conflicting payloads return 409; creation never leaks the code through body or headers.
- Offline delivery, lost reply, receiver deduplication and correlated ACK validation.
- Known-offline work parks without HTTP calls, attempt increments or journal growth; online notification resumes it. Restart restores the pause. A missed notification is recovered by the shared watcher, and unknown online transport errors still retry.
- Journal sequence/CRC checks, partial-tail recovery, complete-record rejection, batching/fsync-before-apply, cancellation, write/apply failure poisoning and close/drain behavior.
- Interrupted caller acceptance remains scheduled; startup rebuilds pending delivery work.
- Legacy snapshot migration preserves IDs, codes, inbox and original files; incomplete/corrupt pairs and second owners fail closed.
- Bounded summary pages and maintained aggregate counts.
- Load-driver uncertainty before and after commit: verify identity before replay, do not repeat an existing booking, preserve raw failure counters.
- Historical snapshot I/O fixtures remain in `tests/legacy_snapshot.py` for comparison only; they are not application persistence.

## Full creation and delivery at scale

| Check | Result |
| --- | --- |
| Distinct HTTP creations | 200,000 POSTs → 200,000 HTTP201 responses |
| Durable guest inbox | 200,000 entries |
| Sender acknowledgements | 200,000 ACKED; 0 pending |
| Identity scan | 200,000 unique reservation IDs, delivery IDs and confirmation codes |
| Wire failures / recoveries in final control | 0 / 0 |
| Contract violations | 0 |
| Forced termination | SIGKILL followed by startup |
| Independent scan after restart | All 200,000 identities unique and present; five lookups matched |

Default scale profile: 1 server CPU / 1 GiB, 1 generator CPU / 512 MiB, 64 concurrent clients, 32 asynchronous delivery coroutines. Full measured results and source hashes are in [optimized-results.json](optimized-results.json); methodology, baseline limitations and earlier driver failures are in [SCALING.md](SCALING.md). A successful finite workload is not an unlimited-scale or production-readiness certificate.

The subsequent offline-first regression used the same resource caps: 200,000 distinct creations while offline, a full scan proving zero attempts on every record, 200,000 parked deliveries, unchanged totals/zero sampled attempts after an additional two-second hold, then one online control. All 200,000 were durably received and ACKed without raw transport errors or recovery POSTs. After SIGKILL/restart, an independent scan found every identity and zero pending work. See [offline-results.json](offline-results.json), which also records the separate real-backend outage UI test. The hold is a bounded observation, not a proof of arbitrary-duration suspension.

## Browser checks

The current brand-aligned interface leads with a prefilled normal delivery, then offers an explicit interrupted-delivery scenario. Both pass against the running Docker stack: actual guest receipt, one inbox effect, code lookup, zero offline attempts and three-stage completion. A fresh working view does not automatically select an old booking; resetting the view preserves history. Chromium checks keyboard reachability and a visible focus outline,320px/390px/1440px layouts without document overflow, no JavaScript errors and no stale setup status. Fresh/received-state core text contrast samples are all at least4.5:1 (minimum sampled5.22:1). This is not a full accessibility certification or a study with independent users. See [visual review](UX_REVIEW.md) and [recorded results](ui-results.json).

`scripts/ui_connection_e2e.py` additionally stops and restarts an actual isolated Docker backend while Chromium remains open. The draft was preserved, mutations disabled, three poll requests occurred during the measured 6.5-second outage window, and the page reconnected automatically. This checks a real service outage, not just the simulated guest-offline switch. Local raw evidence: `artifacts/ui-connection-result.json`.

## Reproduce

```sh
./scripts/check.sh
./scripts/load_check.sh
./scripts/scale_check.sh
```

Separate projects/volumes preserve the normal demo and are removed afterward. Raw logs and screenshots remain local in ignored `artifacts/`. One normal `docker compose up --build -d --wait` starts API, simulator and UI with no additional setup.

## External-delivery gates

- [x] Runtime implemented, locally runnable and independently checked.
- [x] Functional, fault, browser and requested finite-volume checks performed.
- [x] Required README headings, assumptions, tradeoffs and measured limits documented.
- [x] CES reflects the implemented design and known limits.
- [x] Test traffic is synthetic/local; employer attachment/email and private context remain outside the repository.
- [x] Final documentation approved; AI_LOG.md included in version control.
- Publication workflow: feature → dev → main, public main/dev branches. Email submission is a separate action.

## Session and notification workflow

The refined browser regression verifies fifteen workflow checks: inert scenario selection, one explicit POST per send, completion toast visible then expired without polling repeats, New booking preparing without a POST, separate offline/lost-reply cases, zero offline attempts, one saved guest copy, a unified activity row, retained counters across reload, and reset-to-zero while both complete and pending server records remain intact. The pending historical record is reconnected through its Review inspector and completes without another booking POST. The missing-reply case records two attempts and one guest copy. Lookup and inspector are dialogs, and there are no native nested details/summary controls.52Docker unit/integration tests plus restart/Chromium E2E passed; the final browser rerun additionally checks waiting timeline markers.

The latest [UI results](ui-results.json) include the separate actual-backend stop/restart check and the historical-cache ordinary-reload regression. The first updated cache run had an obsolete expected ready-state label; correcting that test assertion yielded a passing rerun. No new bulk benchmark was performed for these frontend-only changes.

## Finder and receiver-code review

Two integration regressions verify that an optional bounded demo join aligns guest copies with the corresponding booking page despite out-of-order receipt, and never exposes an unreceived sender code. Browser regression checks visible main/history/inspector copy actions, successful lookup of an older booking while another is displayed, replacement of the existing receipt/form with the correct data, unchanged API/session totals and no creation POST. Editing an acknowledged reference/contact creates only a draft and leaves the original persisted record unchanged. Codes remain unavailable until the receiver inbox has committed them.
