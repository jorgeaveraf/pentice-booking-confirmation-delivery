# Architecture

Implemented and functionally verified: one FastAPI monolith with a task-focused original static booking desk and local HTTP guest simulator. One owning process, named volume, POSIX ownership lock. Separate test/browser image stages keep the runtime lightweight.

The full-snapshot mutation path was replaced after the200k characterization. AppendJournal streams sequenced/CRC32-checked events, batches concurrent appends, fsyncs before apply/return, preserves accepted writes through cancellation, and fails closed after uncertain write/apply errors. Bookings and Guest keep constant-time identity indexes and bounded striped locks; UI pages default50/max1000 plus maintained counters. The dispatcher uses32 bounded asynchronous delivery coroutines and a native priority queue.

Sender creation includes pending delivery metadata. Receiver records its deduplicated inbox before returning a correlated ACK. Retry interval is capped, count is not. Streaming replay restores pending work. Snapshot-to-journal migration preserves IDs/codes/original files and uses a durable marker to prevent partial imports from serving traffic.

The UI offers three inert scenario choices (standard, offline, lost reply) with expected outcomes, then one explicit send action. After completion the same primary action prepares a new booking without creating one. A single six-second toast announces completion once; persistent progress and receipt remain visible. One activity table joins booking status, attempts and guest-copy count, with inspector/lookup dialogs rather than repeated nested disclosures. LocalStorage stores the browser-owned session IDs/metadata; New session resets only that view/counter scope and preserves all server history and pending work. It makes no benchmark or production-scale claims in the user flow.

Known-offline guest work is parked before attempt persistence or HTTP transmission. A shared five-second eligibility watcher provides fallback resumption; durable online controls wake immediately. Unknown online transport failures still retry indefinitely. Restart restores pending records and the persisted pause. UI backend disconnection is separate: disable mutations, preserve drafts and back off connection polling up to15seconds. The desk now uses the actual attributed Pentice mark and locally served Jost/Hanken fonts on an ivory/gold palette. A one-click normal-delivery form leads, followed by an explicit interrupted-delivery scenario. Receiver confirmation stays hidden until an inbox effect exists; saved/delivered/confirmed progress has text, checkmarks and accessible state. Technical controls remain in disclosures. A prominent backend-outage alert preserves drafts and explains disabled actions.

## Evidence

- `app/journal.py`
- `app/domain.py`
- `app/dispatcher.py`
- `app/migration.py`
- `app/main.py`
- `app/static/`
- `tests/test_journal.py`
- `tests/test_scaled_harness.py`
- `scripts/scale_check.sh`

Frontend refreshes use a shared content-derived CSS/JS revision in generated HTML and no-store document/static responses. This avoids mixing new HTML with browser-cached legacy unversioned assets; validate using a warmed browser context and ordinary reload, not only a clean context.

Successful finder requests load the actual booking and receiver copy into the existing desk/card; they do not create session entries or reservations. Receiver-issued codes are visible/copyable in activity, inspector and guest receipt, with recent-code finder choices. Completed fields are editable drafts, while pending fields stay focusable/read-only. A bounded optional matchReceipts join uses only actual Guest inbox entries and preserves default independent audit pagination.

## Second-stage change-1 protocol

Email/SMS destinations are versioned without changing reservation, delivery or lookup-code identity. A cooperating local receiver durably stages a preparation privately. The sender seals a matching contact version as FINALIZING before the receiver can publish one visible inbox item; a confirmed publication then becomes ACKED. Contact CAS and sender seal serialize on the reservation lock. Stale in-flight envelopes/ACKs conflict. PENDING and FINALIZING reconstruct at restart; publication replay is idempotent. Legacy already-visible matching receipts reconcile before any redirection, preserving the old effect rather than inventing retractability. Real providers do not gain this cooperating protocol automatically. See docs/defense/CHANGE_1.md and the contact-specific tests.
