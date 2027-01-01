# System design: 200-building reservation and payment sync

**Goal.** Sync 200 buildings, tolerate duplicate/delayed events, and expose every finance difference. The supplied Guesty limit is a hard 1 request/second design cap.

```mermaid
flowchart LR
  G[Guesty] --> I[Verified durable inbox]
  S[Stripe] --> I
  I --> W[Per-entity workers] --> M[Mapped versioned records]
  W --> O[Durable outbox]
  M --> R[Daily manifest + exceptions]
  G --> R
  S --> R
```

**Authority and mapping.** Guesty owns reservation identity, property, lifecycle, and commercial snapshot; Stripe owns payment, refund, dispute, fee, and settlement facts. Internal PostgreSQL stores mappings, inbox/outbox, source projections and reconciliation evidence: internal booking ID ↔ Guesty account/reservation ID ↔ Stripe account/payment-intent/charge/refund IDs. Store source, effective/observed time, documented version, and run ID. Never infer payment from reservation total or reservation state from payment events.

**Ingest and order.** Verify signature/schema; persist event ID and payload reference in a durable inbox before acknowledging. Deduplicate event IDs, but evaluate distinct IDs for the same entity/type. Serialize per entity. Apply only a newer documented monotonic version; never order by arrival/timestamps. Without one, mark dirty and fetch the current Guesty reservation or Stripe object before changing state. Retain event/fetch evidence. A transactional outbox uses stable idempotency keys; retries do not guarantee exactly-once external effects.[2][3]

**API budget and freshness.** A single Guesty limiter enforces 1 request/second across all buildings/workers, no bursts: reserve 0.2/sec for urgent booking changes and allow routine backfill 0.8/sec. Stripe has a separate limiter and budget; Stripe calls can run in parallel with Guesty work. Honor each provider’s throttling and retry guidance. Webhooks trigger targeted refresh; periodic delta sync repairs misses. Prioritize near-term arrivals, check-ins, cancellations, and unsettled money.

**Recovery.** Replay committed jobs after a crash; advance cursors only after complete pages commit. Back off transient failures/429s with jitter. Quarantine permanent schema/mapping failures with an owner; never silently drop them or advance a completeness watermark.

**Capacity assumption.** Assume 100 active reservations/building (20,000 total) and 100 complete records/page; verify field coverage before counting a page as reconciled. The minimum Guesty list sweep is 200 pages: 200 seconds at 1 request/second, or 250 seconds at the 0.8/sec routine allocation, plus latency/retries. Stripe pages use its separate budget and can run in parallel. One Guesty detail fetch per reservation takes at least 20,000 seconds (5h 33m 20s) at 1/sec, before other calls. Use targeted daily repair, not instant full refresh.

**Daily finance control.** At a fixed UTC cutoff, write a manifest with source/account, window, cursors/counts, field coverage/completeness, late-event watermark, and totals. Reconcile internal mappings to Guesty reservation snapshots and Stripe balance transactions/payments/refunds/disputes/fees. Compare integer minor units by currency and accounting date; never sum unlike currencies or equate gross booking value with net settlement. Every item is `MATCHED`, `EXCEPTION` (owner/reason/action), or `UNKNOWN` (incomplete/unavailable source). Unresolved exceptions remain visible; report zero silent mismatches only when every item is matched or explicitly exceptioned, and report source incompleteness separately. Record late events as versioned adjustments referencing the prior manifest.

**Observability and alerts.** Track inbox/outbox age, per-building freshness, duplicate/dedupe counts, dropped/invalid events, provider 429s/budget, manifest completeness, and oldest exception. Initial thresholds: page on webhook lag >5 minutes, urgent queue age >15 minutes, any dropped valid event, or incomplete daily manifest; warn on finance exceptions >1 business day. Show each building’s last success and next owner/action.

Sources: [Guesty rate limits][1] · [Guesty webhooks][2] · [Stripe webhooks][3] · [Stripe balance transactions][4]

[1]: https://open-api-docs.guesty.com/docs/rate-limits
[2]: https://open-api-docs.guesty.com/docs/webhooks
[3]: https://docs.stripe.com/webhooks
[4]: https://docs.stripe.com/api/balance_transactions
