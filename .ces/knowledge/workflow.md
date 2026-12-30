# Workflow

Work follows `main` → `dev` → `feature/booking-confirmation-delivery`; merge feature into dev only after scope and checks are complete. Main is the release-ready baseline. The four-hour challenge cap includes planning, implementation, tests, and documentation. Verify actual Docker and failure scenarios before documenting commands as passed. Public publication requires a final content check and Jorge’s explicit authorization.

## Evidence

- `AGENTS.md`
- `TIMELOG.md`
- `docs/ACCEPTANCE.md`
- `README.md`

CES is initialized and active in this local repository. Its ledgers capture confirmed decisions and implementation results as work proceeds; retain executable acceptance evidence. Jorge approved the final documentation and authorized public main/dev branches. AI_LOG.md is tracked as part of the delivery; email submission remains a separate user action.

Verification: scripts/check.sh creates a separate Compose project/volume and cleans it after unit/integration, two container-restart phases and Chromium UI checks. Default localhost demo state is not test state.

Finite-volume verification: scripts/scale_check.sh creates distinct bookings through HTTP, scans recipient identities, force-stops/restarts the owner and independently verifies persisted results. Resource profiles are explicit. Do not substitute the seeded queue probe or duplicate POST workload for this test.
