# Change-1 verification

- **72 unit/integration tests passed** locally and in the Linux Docker test image; Ruff passed and the browser script syntax check passed.
- The baseline Docker protocol ran through offline parking, lost private-preparation acknowledgement and two restarts, then one confirmed guest copy.
- The added Docker contact protocol created one reservation, changed Email → SMS, restarted, lost a preparation acknowledgement while no copy was visible, changed SMS → Email, restarted again and delivered exactly one copy to the latest Email contact. A post-seal edit returned 409.
- The baseline Chromium workflow passed, including session reset, lookup, visible codes, history, notification, preserved drafts and mobile layout.
- A separate Chromium workflow changed a waiting Email contact to SMS through the actual form and finished with one SMS-labelled receipt at the new number. Widths 1440, 390 and 320 passed without overflow or JavaScript errors.
- API fault tests hold an old acknowledgement across a concurrent contact edit; stale version sealing and publication are rejected. Another test loses the publication response after its visible effect, reloads the app from the same journals, and verifies idempotent completion of FINALIZING work. These are HTTP fault-injection/app-lifecycle tests, separate from the real container restarts above.
- Upgrading the ordinary localhost demo preserved all **17 reservations and 17 receipts**, their delivery identities, contacts, states, attempt counts and confirmation codes. Old records received Email/version-1 defaults. A read-only browser check verified the new channel control and a connected service without adding demo bookings.
- The system-design PDF is **one A4 page**; its rendered page was inspected. The accompanying Markdown keeps the primary provider references.

Reproduce with `./scripts/check.sh`. It uses a separate Compose project and volume, then removes only its own containers/volume. The usual demo and data remain on localhost:8000.

The original 200,000-booking performance evidence was not rerun for this changed delivery protocol. It is retained as historical baseline evidence, not a performance claim for change-1.
