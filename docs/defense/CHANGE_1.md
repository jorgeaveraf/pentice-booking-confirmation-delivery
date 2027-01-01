# Change 1 — email/SMS and contact changes

## Approach in five lines

1. Keep one delivery ID/code; version the selected email or SMS contact.
2. Accept contact edits only before a matching acknowledgement durably seals that version.
3. Stage privately; reject stale versions before publishing to the sealed destination.
4. Deduplicate publication and resume pending/finalizing work after crashes or lost replies.
5. After sealing, edits conflict; this local protocol cannot retract real messages already sent.

## Run and try it

```sh
docker compose up --build -d --wait
```

Open [localhost:8000](http://localhost:8000), choose **Guest offline**, select Email or SMS, and send. Use **Change delivery contact** to enter a new destination/channel. Reconnect the guest: only the latest destination appears in its single confirmation. Use a synthetic email or E.164-shaped number such as `+15555550123`; no real messages leave this application.

API: `POST /bookings` accepts `reservationId`, `guest`, and `channel` (`EMAIL` default or `SMS`). `GET /bookings/{reservationId}` exposes current status/contact version without the code. `PATCH /bookings/{reservationId}/contact` accepts `guest`, `channel`, and `expectedVersion`. Repeating the current target is a no-op; a stale conflicting edit or a target change after sealing returns 409.

## The acknowledgement boundary

The new requirement cannot be met by blindly resending a message to a changed phone/email after a lost acknowledgement: an irreversible message may already have reached the old recipient. This extension therefore changes the simulated delivery contract. A receiver **preparation acknowledgement** confirms a private durable stage, not a visible inbox effect. The sender atomically validates and persists that version as `FINALIZING`; that durable commit is the acknowledgement boundary. Contact edits and sealing share the reservation lock, so one wins and the other sees the new version/state. Only the sealed destination can then be published.

A lost preparation reply leaves the booking `PENDING` and changeable, with zero visible old-contact copies. An old reply arriving after an edit cannot seal that old version. Once sealed, contact changes conflict rather than claim an already acknowledged delivery can be redirected. If the publication reply is lost, the record stays `FINALIZING`; restart republishes the identical stable identity and the receiver returns the same inbox item. `ACKED` means publication is confirmed and retries stop.

This is a cooperating local recipient simulator, not proof of retractable SMS/email or exactly-once behavior from a real provider. A production provider would need an equivalent reservation/commit contract; otherwise the honest API outcome for already-sent/uncertain work is a conflict or explicit uncertainty, not an automatic resend. An acknowledgement is this protocol's receiver receipt, not proof that a person read a message.

## Compatibility and verification

The original submission remains on `main`/`dev`; this extension is on `change-1`. Existing journal records gain default Email/contact version 1 during validation, without rewriting identities or resetting the volume. Previously acknowledged records remain immutable; a pending old-version receipt must be reconciled rather than rewritten.

The original 200,000-booking measurements remain historical baseline evidence. They have not been repeated for this two-phase extension and are not represented as new performance measurements.

Verification covers email↔SMS, private preparation, stale edits and acknowledgements, an old acknowledgement delayed across a contact change, duplicate publication, missing publication receipt, and recovery from pending/finalizing states. See the change-specific tests and [verification receipt](VERIFICATION.md) for the actual run results.
