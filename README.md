# Booking Confirmation Delivery

Pentice code challenge. **Current status: requirements and architecture planned; application not implemented yet.** Everything is local; no remote repository is configured.

The goal is a booking API with unique five-character confirmation codes and durable, acknowledged delivery to a simulated guest. The creation response must not carry the code.

## HOW TO RUN

Pending implementation and verification. The proposed entry point is Docker Compose for one monolith serving the API, lightweight embedded UI and simulated guest, with a test command and a reproducible failure scenario. Commands will be added only after they have actually passed.

## ASSUMPTIONS

- Synthetic guests and local delivery only. No email, push, cloud or other real external delivery service.
- A visible confirmation means one persisted guest inbox item. Network delivery attempts may repeat; the receiver deduplicates them before producing that observable result.
- Eventual delivery assumes the guest and server eventually become available, storage remains intact, and the guest eventually sends a valid acknowledgement.
- One API process/worker owns its file-backed store; the guest owns a separate store. Horizontal scaling is outside this file-based design.
- Reservation IDs are stable client business keys. A repeated identical booking returns the same operation; a conflicting payload is rejected.
- Codes are uppercase alphanumeric. They remain unique across the persisted booking inventory. Collision handling is tested.
- Booking and pending delivery are written together in one atomic file snapshot. Receiver inbox and deduplication are also persisted together. All filesystem operations are asynchronous to callers.

## NOT BUILT

At this planning stage, no API, worker, guest simulator, UI or container runtime has been implemented. Planned exclusions: databases including Redis/SQLite, real messaging providers, multi-instance deployment, OAuth, Kubernetes and cloud deployment. The planned lightweight demo panel is embedded in this same FastAPI monolith and is implemented after the core acceptance suite passes; it never becomes a separate frontend project.

## AI LOG

See [AI_LOG.md](AI_LOG.md). AI is being used to interpret requirements, review existing stack conventions and propose architecture. Jorge remains responsible for reviewing and understanding every delivered line. No claim of unaided work is made.

## TIME SPENT

See [TIMELOG.md](TIMELOG.md). Planning counts toward the four-hour cap. An earlier brief review was not timed and will be disclosed; its duration must not be invented. Estimates and budget reserves are not actual time worked.

## Delivery plan

[Expected versus proposed delivery](docs/DELIVERY_PLAN.md) · [Architecture and tradeoffs](docs/ARCHITECTURE.md) · [Acceptance checklist](docs/ACCEPTANCE.md)

The original employer brief and email remain outside this repository. Public GitHub publication will occur only after the final readiness/security check and Jorge's explicit authorization.
