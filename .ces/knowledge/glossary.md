# Glossary

- **Outbox:** Persisted pending-delivery state owned by the booking API.
- **Delivery ID:** Stable identifier reused across attempts for one booking.
- **ACK:** Valid acknowledgement of a persisted guest delivery.
- **Guest inbox:** Separate persisted receiver state whose deduplication permits one visible item despite repeated transport attempts.

## Evidence

- `docs/ARCHITECTURE.md`
