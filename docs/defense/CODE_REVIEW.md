# Code review: Guesty webhook handler

## Scope

This review covers only the supplied handler. It does not implement or validate it against a running system. The snippet does not establish the deployed framework, subscribed Guesty event/version, tenant model, retry policy, or whether helper functions are synchronous; those are production questions, not claims about unseen code.

## Findings, in priority order

### Critical — secrets and guest data are written to logs

`console.log('guesty event', event, process.env.GUESTY_SECRET)` exposes the webhook signing secret and the complete event. The event and generated message can contain guest names, phone numbers, reservation details, and other personal data. Anyone or any log processor with access could reuse the secret to forge deliveries and see guest data; log retention and exports widen the exposure.

**Fix:** remove the secret and raw event from logs. Rotate the exposed secret if this ran anywhere real. Use structured, allowlisted metadata such as verified event ID/type, tenant reference, outcome, duration, and a safely pseudonymized reservation reference. Redact errors and restrict log access and retention. OWASP specifically advises against logging signing secrets and full payloads containing personal data. ([OWASP Webhook Security](https://cheatsheetseries.owasp.org/cheatsheets/Webhook_Security_Cheat_Sheet.html), [OWASP Logging](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html))

### Critical — no sender authentication is visible

Any caller able to reach this route can submit a forged `confirmed` reservation and trigger a message. Guesty documents a unique signing key per subscription and directs receivers to validate using Svix. The snippet shows no signature verification. Verify the exact provider contract for the active subscription, using the official Svix library, raw request bytes, and the correct secret; reject invalid signatures before acting. Do not invent a signature header or algorithm from this example. ([Guesty: Subscribe to webhooks](https://open-api-docs.guesty.com/docs/webhooks), [Svix: Verifying webhooks](https://docs.svix.com/receiving/verifying-payloads/how-manual))

### High — side effects are not durably coordinated or deduplicated

There is no durable inbox/event record or idempotency key in the shown flow. Guesty documents retries and possible duplicate and out-of-order events. A retry can therefore generate and send another SMS; a crash after the SMS but before `db.messages.insert` can also leave the system unable to tell whether delivery happened. A fast repeated event can race with the first request.

**Fix:** after signature verification, validate and durably record the event under a unique provider event ID (Guesty documents `svix-id` and `meta.eventId` for deduplication). In one local transaction, record the accepted state transition and create one outbox item with a stable idempotency key. A worker sends from the outbox and records provider receipts; the receiver must also deduplicate. Acknowledge only once the event is durably accepted. This provides at-least-once transport with deduplicated observable processing; it does not make arbitrary SMS-network effects exactly-once. ([Guesty: ordering and duplicates](https://open-api-docs.guesty.com/docs/webhooks), [OWASP Webhook Security](https://cheatsheetseries.owasp.org/cheatsheets/Webhook_Security_Cheat_Sheet.html))

### High — send is unawaited, while the handler reports success unconditionally

`sendSms(...)` is not awaited, so a returned promise may reject without being observed and execution may proceed to persist a message that was never sent. Conversely, the send may succeed and the process may fail before persistence, making a retry send again. The final `200` is sent regardless of the helper's outcome. The awaited LLM and database calls also sit on the webhook request path and may exceed Guesty's documented 15-second acknowledgement window, causing retries while work may already be underway. ([Guesty: handling and delivery behavior](https://open-api-docs.guesty.com/docs/webhooks))

**Fix:** make the request path authenticate, validate, and persist the inbox/outbox record, then return success after durable acceptance. Perform LLM and SMS work asynchronously with bounded per-attempt timeouts, observable states, idempotency, and retry/backoff policy. Surface terminal failures for review; do not mark a message sent merely because it was queued.

### High — status alone may be stale or out of order

The handler acts on `reservation.status == 'confirmed'` without checking event type/version, current reservation state, or later cancellation/changes. A delayed confirmation could send after a cancellation, and a duplicate update can repeat the send. Guesty states that events can arrive out of order and recommends deduplication and using fresh object data rather than event arrival order.

**Fix:** only handle documented subscribed event types and supported payload versions. After durably recording the event, fetch the current reservation when required and reconcile using documented version/update fields. Enforce an explicit state machine so cancellation, modification, and confirmation transitions cannot send stale messages. Do not assume `status` or this payload shape is valid for every Guesty event; inspect the actual subscribed event contract first. ([Guesty: payloads, ordering and duplicates](https://open-api-docs.guesty.com/docs/webhooks))

### High — tenant and property ownership are not established

The snippet selects a reservation from the incoming body and uses `houseRules` without showing how either is bound to the authenticated Guesty account, property, or message destination. In a multi-tenant service, a valid event or lookup mistake could apply another property's rules or send from the wrong account.

**Fix:** derive the integration/tenant from the verified endpoint configuration, then confirm the reservation belongs to that tenant and property using authoritative stored or freshly fetched Guesty data. Load only that property's approved rules and SMS credentials. Reject mismatches and log a redacted security event.

### High — untrusted fields are passed into an LLM without guardrails

The guest name is interpolated into a prompt, and the output is sent directly to a guest. The snippet does not constrain output, establish that rules are authoritative, guard against instruction-like content in untrusted fields, or check for invented/unsafe operational claims. A malformed name or poisoned upstream data could influence the generated message.

**Fix:** prefer a deterministic, reviewed template populated from validated fields. If generation is necessary, keep guest-provided and upstream text explicitly marked as data, provide only tenant-authorized rules, constrain the task and output schema, validate the output against policy and known facts, and use a safe template fallback on timeout or invalid output. Do not let model output choose recipients, alter rules, or initiate side effects. Treat prompt-injection defenses as layered controls, not a guarantee.

### Medium — payload shape and values are not validated

Direct access to `event.reservation` and nested guest fields can throw on missing, null, malformed, or unexpected values. Loose equality accepts coercible values, and there are no visible content-type, body-size, phone-number, event-type, timestamp, or schema checks. The official Guesty docs note that payload detail varies by event/version and that newer events may be lean.

**Fix:** enforce request size and content type limits, parse against a strict schema for the exact subscribed event/version, require the fields needed for this action, normalize and validate phone numbers, and reject unsupported or malformed data before queuing. Fetch full reservation details from Guesty when required. ([Guesty: interpreting payloads](https://open-api-docs.guesty.com/docs/webhooks), [OWASP Webhook Security](https://cheatsheetseries.owasp.org/cheatsheets/Webhook_Security_Cheat_Sheet.html))

### Medium — failure policy and operational controls are absent from the example

The snippet has no explicit behavior for LLM/database/SMS errors, timeouts, rate limiting, retry storms, or dead-letter/manual recovery. This is not proof that the surrounding service lacks those controls, but they are required before production use. Guesty retries failures and can disable an endpoint after sustained failures, so prolonged errors can stop future delivery.

**Fix:** define generic response codes (no stack traces or secrets), durable retry and reconciliation policy, dead-letter/manual replay path, per-tenant and global rate limits, concurrency caps, and alerts for signature failures, queue age, provider failures, and endpoint health. Preserve provider event IDs to trace a delivery without retaining raw PII. ([Guesty: retries and auto-disable](https://open-api-docs.guesty.com/docs/webhooks), [OWASP Webhook Security](https://cheatsheetseries.owasp.org/cheatsheets/Webhook_Security_Cheat_Sheet.html))

### Example-level defect — `houseRules` is not defined in the supplied scope

As written, the template references `houseRules` without declaring or loading it in the snippet. If it is not supplied by an enclosing scope, this throws before SMS or persistence. If it is supplied globally, the example still does not show tenant/property scoping. Resolve it explicitly from the verified reservation's property before composing any message.

## Verification required before production

Use synthetic reservations and the exact active Guesty subscription. Cover valid/invalid signature, raw-body tampering, duplicate/replayed IDs, out-of-order confirmation and cancellation, malformed and oversized payloads, cross-tenant reservation mismatch, slow/failing LLM and SMS provider, process restart after durable enqueue, and repeated worker delivery. Assert one durable inbox record and one observable recipient inbox item for the simulated protocol, while accurately reporting provider/network uncertainty. Monitor acknowledgement latency and verify it remains below Guesty's documented window. No production behavior is established by this snippet alone.
