# Pentice challenge boundaries

- This project is independent from Presence, Brunova production and all HP workers. Do not contact other chats. Public GitHub publication and promotion through dev to main were authorized by Jorge; keep future publication changes within explicit user scope.
- Follow main → dev → feature branches. Work on feature/booking-confirmation-delivery. Merge feature to dev only after the agreed scope is implemented and checked; main is the release-ready baseline. No automatic merges or publication.
- Maximum four hours of total challenge work, including planning, debugging, tests, documentation and AI-assisted work. Read TIMELOG.md before continuing. Record actual active work honestly; never report an estimate as measured time. Stop or reduce scope before exhausting the cap.
- No database, including Redis or SQLite. Use file-backed persistence with an asynchronous storage interface; use a single owning API process.
- Never send confirmations to a real email/push/webhook service. The transport destination is a fixed local simulated guest, never a user-supplied callback URL.
- At-least-once transport plus durable receiver deduplication gives one observable inbox item in this simulated protocol. Do not claim exactly-once network delivery or exactly-once arbitrary external side effects.
- Preserve pending outbox state across restarts. Retry indefinitely until valid ACK, with a bounded maximum delay, not a bounded number of attempts.
- Do not include the employer PDF/email, personal CV, private context, real contacts, keys or runtime data in a future public repository.
- Report implemented, tested and proposed behavior separately. A Dockerfile or test plan is not proof of a successful container E2E.

- User-approved topology: a monolith. Embed the lightweight HTML/CSS/JS frontend in the FastAPI repository, application, image and default Compose service. No independent frontend server/container. The simulated guest is a module/demo router with its own persisted inbox; distinguish fault simulation from real external device testing. Native asynchronous queue state is reconstructed from the persisted outbox.

<!-- CES:BEGIN -->
CES applies only when `ces activation . --json` reports READY. Otherwise ignore this section. Read only relevant `.ces/knowledge/` files: architecture, conventions, decisions, glossary, workflow, known-errors. When this task confirms a durable project change, update only its affected ledger file now; ordinary edits need no ledger work. BRAIN stays root. For substantial bounded mechanical work, resolve WORKER with `ces models resolve WORKER --repo . --json` and pass its spawn fields to native `spawn_agent`; review and validate its result. Handle tiny tasks directly.
<!-- CES:END -->

Second-stage assignment: work on `change-1` from the submitted `main` baseline. Jorge authorized completing requirement change, code review, system design and a Gmail draft containing his two Loom links. Publish the reviewable change branch only; keep `main` and `dev` at the original submission. Never send the email.
