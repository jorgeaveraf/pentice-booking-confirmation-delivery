# Visual and interaction review

## What was wrong

The previous screen used an invented “P” monogram and a dark palette unrelated to the public Pentice identity. The submit action was separated from its inputs. Booking creation, delivery fault injection, receiver state and technical controls all competed for attention. The page opened an old selected delivery while the form already contained the next booking reference. A confirmation-shaped panel appeared even before anything had been delivered. A service outage was mostly a small header label.

## Changes

| Principle | Implemented behavior |
| --- | --- |
| Lazy User First | Prefilled synthetic booking and one primary Send confirmation action, directly below its fields. The normal scenario sets its sample guest online, as stated beside the action. No setup, copy/paste or required technical controls. |
| At a Glance | Two explicit regions: your booking and the guest's confirmation. Saved → Delivered → Confirmed progress uses text and checkmarks, not color alone. A fresh view starts with an actionable empty state, while persisted history remains available. |
| Non-Tech User Friendly | Explain the interrupted-delivery example before starting it. Reconnect the guest is the immediate recovery action. Attempt counts, ACK identities and manual switches live in optional disclosures. Backend outages have a prominent explanation and retain the draft. |

The mark is the actual unmodified Pentice public-site mask, not a reconstructed symbol. The light ivory/gold palette and Jost/Hanken typography follow the public site, with local font files and readable text contrast. Brand/font sources and font licenses are in `app/static/assets/ATTRIBUTION.md`. This remains an independent candidate demo, not an official Pentice product.

## Verification scope

The browser E2E checks normal delivery first, then offline pause/lost acknowledgement recovery, one guest copy, confirmation lookup, keyboard access, progress state and responsive rendering. A separate test stops and restarts the actual isolated Docker backend and verifies the alert, retained draft and disabled/recovered actions. This is functional and visual inspection by the implementer, not a study with independent users or a full WCAG certification.

Reference reviewed: https://www.pentice.com/ (29 December 2026). No apartment photography, real bookings or user contacts are needed by this demo. The runtime makes no request to the Pentice site or a font CDN.

## Recorded results

- 50 unit/integration tests passed in Docker, followed by actual restart and Chromium E2E workflows.
- Normal creation, confirmed guest copy, code lookup, interrupted delivery with zero offline attempts, recovery from a lost acknowledgement and history-preserving reset passed.
- Keyboard navigation reached the primary action with a visible focus outline. Progress includes checkmarks and accessible completion labels.
- No horizontal document overflow at320px,390px or1440px; the primary action is reachable in each viewport. Additional manual rendered checks covered768px and1024px.
- Fresh/received-state core text contrast samples were all at least4.5:1 (lowest sampled ratio5.22:1). No JavaScript errors or stale setup message. These samples are not an exhaustive accessibility audit.
- The actual Docker stop/restart test preserved the draft, displayed/recovered the service alert, disabled sending during the outage and reconnected automatically.

Aggregate results and frontend source hashes: [ui-results.json](ui-results.json). The first new browser-test run failed on an obsolete test selector (`#technical-details`); the selector was corrected to the existing class and the complete suite passed afterward. That failed run did not reveal a runtime/data defect and is retained in local artifacts.

## Cache coherence follow-up

The user confirmed that a browser cache mixed the new HTML with old dark styles/JavaScript. The app now embeds one content-derived revision in both stylesheet/script URLs and serves document/static responses with no-store.52unit/integration tests and the complete Docker/Chromium suite passed. A separate regression deliberately warmed a Chromium context with the historical f50af29 unversioned assets, proved actual browser cache hits, then used an ordinary reload without clearing cache. It loaded the versioned current assets and completed one booking against the actual isolated Docker backend. [Recorded cache regression](cache-results.json). This uses a reproducible seeded cache, not the user's private browser profile.

## Session workflow and notification refinement

The subsequent user review identified overlooked completion text, duplicate new-booking actions, a fault button that created unexplained reservations, nested disclosures, repeated history/inbox data and no clear counter reset. The revised interface addresses them directly:

- A single bottom-right completion toast lasts six seconds and does not restart on polling. Hover/focus can pause its dismissal; status/progress/guest receipt persist independently. Errors remain inline.
- One primary action sends; after completion it becomes New booking and only prepares the next form. Current identifiers remain aligned with the displayed confirmation.
- Standard / Guest offline / Lost reply are inert selections with an expected-result explanation. Sending is always explicit.
- New session returns local session counters to zero without HTTP creation/deletion, including when a record is pending. History and the pending server delivery remain intact; Review can reconnect it. Scope and persistence are stated in the UI.
- One activity table consolidates status, attempts and guest-copy count. A right-hand inspector and a focused lookup dialog replace the nested disclosure forest.
- Original mark, licensed fonts and the ivory/gold brand palette remain. Desktop density, readable controls, mobile card rows and the true off-canvas skip link were visually rechecked.

These session counters are browser presentation state, not a reset of the durable sender/receiver inventories or evidence that old work was erased. The historical200kbenchmark remains separate; no new scale claim was inferred from UI changes.
