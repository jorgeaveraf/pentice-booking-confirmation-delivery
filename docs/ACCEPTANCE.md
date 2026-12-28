# Acceptance and evidence

Verified locally on 28 December 2026: Python3.12 on Mac ARM64, Linux ARM64 application/test containers, and headless Chromium. No claim of Windows-native, AMD64, physical guest-device, real messaging-provider or power-cut testing.

## Automated results

**29 unit/integration tests pass.** The complete Docker check also executes three protocol phases around two actual container restarts and a rendered Chromium UI workflow.

| Requirement / failure case | Evidence | Result |
| --- | --- | --- |
| Five-character alphanumeric code, booking persistence and lookup | `test_creation_lookup_no_code_leak` | PASS; code absent from POST body and headers, present in guest delivery/lookup |
| Code collision never overwrites another booking | `test_collision_regenerates_without_overwrite` | PASS with forced repeated candidate |
| Concurrent identical bookings create one delivery; conflicts rejected | `test_concurrent_duplicates_and_conflict` | PASS; 20 concurrent submissions, exactly one creation |
| Offline guest retains pending work; no attempt-count exhaustion | `test_offline_lost_ack_then_deduplicated_success`, backoff unit test | PASS; capped interval, no terminal attempt-count branch |
| Lost ACK after guest commit does not duplicate inbox | Guest persistence unit test, integration sequence and container protocol phases | PASS; repeated attempts, one visible confirmation |
| Restart restores sender work and receiver deduplication | `test_restart_recovers_pending_and_guest_dedup`, `scripts/protocol_e2e.py` | PASS; real container restarts before/after simulated ACK loss |
| Queue startup recovery and new-booking scheduling | `test_dispatcher_recovers_queue_and_new_booking_not_blocked` | PASS |
| Valid ACK replay stable; mismatched/negative/missing ACK rejected | ACK unit/integration tests | PASS |
| Write failure never reports accepted creation | `test_storage_failure_no_acceptance_no_delivery` | PASS;503, no queued uncommitted delivery |
| Pre-replace failure preserves prior snapshot | Storage fault unit test | PASS; temporary file removed |
| Post-replace uncertainty fails closed | `test_uncertain_write_failure_fails_closed` | PASS; subsequent operations refused until reload |
| Cancellation cannot release a lock mid-write | `test_cancelled_write_completes_before_lock_is_released` | PASS |
| Cancelled caller cannot leave a committed booking unscheduled | `test_cancelled_caller_cannot_leave_committed_delivery_unscheduled` | PASS |
| Async disk interface / concurrent writes | Thread identity and25 concurrent store updates | PASS |
| Corrupt/missing state or second process | Startup rejection tests | PASS; no silent reset |
| One-command Docker startup | `docker compose up --build -d --wait` | PASS; named volume initialized, non-root service healthy |
| Real rendered UI | `scripts/browser_e2e.py` | PASS in Chromium; offline creation, lost ACK, one inbox entry, confirmed sender and lookup |
| Desktop/mobile layout | Chromium1440×1100 and390×844 screenshots | PASS; no document overflow; mobile delivery records rendered as cards |
| Rendered core text contrast | Form field, primary button and description | PASS; ratios15.25,9.38 and8.47; not a full accessibility certification |
| JavaScript / Python static checks | `node --check`, Ruff check and format check | PASS |

## Reproduce

```sh
./scripts/check.sh
```

The script uses a unique Compose project, a separate volume, optional test images and port18080. It cleans that test environment and preserves the normal localhost demo. Raw execution logs and desktop/mobile screenshots remain local in ignored `artifacts/`. Browser installation dependencies are not included in the application image.

The receiver's visible inbox is the deduplicated effect. Retries are deliberately permitted on the network. No literal exactly-once packet-delivery guarantee is claimed.

## Delivery gates

- [x] Core implementation and embedded monolith complete.
- [x] Unit, complementary integration/contract/concurrency/fault tests and real-container/browser E2E executed.
- [x] Required README headings and explicit assumptions/limits documented.
- [x] CES updated with confirmed implementation decisions and recovery behavior.
- [x] Synthetic data only; employer PDF/email remain outside the repository.
- [ ] Jorge reviews the local ignored AI_LOG.md and authorizes adding its approved version.
- [ ] External submission/public remote, branch promotion and publication authorized and performed. None performed in this implementation turn.

TIMELOG.md records the measured interval and unmeasured preparation separately; test results do not establish an exact duration for earlier untimed review.

## Additional load characterization

- 200,000 mixed HTTP requests completed with 32 concurrent clients, zero unexpected statuses/timeouts and no server restarts. This is small-inventory request handling, not 200,000 new inserts.
- A 200,000-record persisted backlog recovered all queue identities, but sampled transitions took 5.63–7.05 seconds each. Processing at that volume is a confirmed performance limitation, not an accepted scalability target.
- See [LOAD_TESTS.md](LOAD_TESTS.md) and aggregate [load-results.json](load-results.json). Functional correctness and volume suitability are separate conclusions.
