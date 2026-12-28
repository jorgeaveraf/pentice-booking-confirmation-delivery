# Acceptance checklist — not executed yet

All entries are planned, not passing test claims. Use only synthetic data and a local simulated transport.

- [ ] Create a booking; confirm the code is persisted, exactly five alphanumeric characters and absent from the creation response and headers.
- [ ] Resolve the code to the right reservation; unknown code returns404.
- [ ] Force a random-code collision; both distinct reservations retain distinct codes, without overwriting either record.
- [ ] Concurrent identical POSTs create one booking/outbox entry; conflicting reuse of reservationId returns409.
- [ ] Keep guest offline through multiple attempts; booking and delivery stay pending. Bring it online and observe one inbox item and acknowledged sender state.
- [ ] Receive and persist a confirmation but lose the ACK; sender retries, receiver inbox remains one item and the next ACK stops retries.
- [ ] Restart sender with a pending entry; after restart it resumes delivery from persisted state.
- [ ] Restart guest after persisting inbox but before ACK; subsequent delivery is deduplicated and acknowledged.
- [ ] Repeat a valid ACK; state remains acknowledged. Reject unknown/mismatched acknowledgement identifiers.
- [ ] Inject a file-write failure; never claim a successful booking or deliver an uncommitted confirmation.
- [ ] Demonstrate that permanent offline state does not silently exhaust a maximum retry count.
- [ ] Clean Docker Compose startup, health checks, volume persistence and shutdown actually pass before documenting those commands as verified.
- [ ] Provide automated scenario/test commands and a short human-readable result.
- [ ] Optional demo panel accurately reflects server/guest state and never claims delivery before ACK.
- [ ] README includes HOW TO RUN, ASSUMPTIONS, NOT BUILT, AI LOG and TIME SPENT, including tradeoffs and actual limitations.
- [ ] Stop within the four-hour total-work cap; distinguish measured intervals, estimates and unmeasured earlier review.
- [ ] Final public-content scan: no employer attachment/email, credentials, private project code, CV or real guest data. No remote or public publication until authorized.
