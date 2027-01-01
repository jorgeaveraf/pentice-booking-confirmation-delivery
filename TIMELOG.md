# TIME SPENT

**The cadence was direction → agent execution → evidence → review.**

I used voice to establish the outcome and ask the questions that shaped the design. Panky implemented and verified between reviews. I then raised the acceptance bar where the result was technically correct but insufficient: large-volume processing, meaningful offline behavior and a product someone could understand without engineering context.

## The delivery cadence

| Recorded interval | My direction | Agent execution and outcome |
| --- | --- | --- |
| **03m 45s · Kickoff** | Task the agent with the brief, my existing stack, the time limit and a local-first delivery plan. | Inspect context, compare options and prepare the repository for implementation. |
| **15m 24s · Working baseline** | Build a monolith; make Docker the entry point; finish the failure-path E2E rather than stop at a plan. | Implement API, local receiver, native queue, persistence and UI; run container/browser checks for retries, lost acknowledgements and restart recovery. |
| **10m 06s · Challenge the baseline** | Test hundreds of thousands of requests **and** queued records. | Distinguish repeated HTTP traffic from new bookings. Expose the snapshot-rewrite bottleneck instead of treating a recoverable backlog as fast processing. |
| **44m 04s · Earn the scale claim** | Make demonstrated scale the differentiator; optimize the bottleneck and prove the complete flow. | Introduce incremental journals and indexes, diagnose transport failures, then complete the separate clean 200,000-booking control and forced-restart audit. |
| **14m 03s · Remove wasted work** | Question why attempts continue when the guest is known to be offline. | Park unavailable work; verify zero attempts across a 200,000-record offline backlog, then deliver after reconnection. |
| **13m 03s · Establish the product bar** | Reject the generic UI; require Pentice's identity and an obvious starting point. | Rework branding, hierarchy and first use; check responsive rendering, keyboard interaction and actual backend outage recovery. |
| **06m 51s · Fix the delivered experience** | Identify a stale-cache mismatch during review. | Version assets by content and test an ordinary reload from a warmed legacy browser context. |
| **25m 59s · Simplify the workflow** | Require visible feedback, understandable scenarios, merged activity and a safe count reset. | Separate selection from sending; add one-shot toast, session controls and unified activity. Verify history and pending work survive. |
| **19m 20s · Close interaction gaps** | Require in-place lookup results, discoverable codes and an editable booking reference. | Fix the receipt/finder flow and draft transition; finish with 54 unit/integration tests and separate browser/restart checks. Prepare the first documentation review. |
| **05m 29s · Package the case** | Reject a task diary; explain the engineering decisions and how I direct agentic delivery. | Rewrite README, time record and AI log around the actual prompt cadence, measured outcomes and reviewable evidence. |
| **01m 08s · Release verification** | Approve final documents and promote the delivery through dev and main. | Include the AI log, repeat all 54 tests plus restart/Chromium E2E, and prepare public main/dev branches. |

## What the time bought

A one-command application, an observable delivery contract, a tested 200,000-booking workload and a product flow refined through hands-on review. The key leverage was **asking the next useful question and requiring proof**, while delegating implementation, test execution and diagnosis to the agent.

The earlier HTTP-only result was not accepted as proof of 200,000 new bookings. The first interface was not accepted because tests passed. Both decisions changed the delivered result.

## Accounting

**2h 39m 12s recorded.** Build, download, test and benchmark waits are included inside active intervals. Parallel agent work is counted once within its enclosing interval. Waiting between user turns and overnight gaps is excluded.

Initial briefing and some setup were untimed and remain additional; no exact all-in duration or hypothetical “hours saved” is claimed. The challenge's four-hour limit includes AI assistance and documentation. [Timestamp ledger](docs/TIMELOG_DETAIL.md).

The subsequent defense/requirement-change assignment has a [separate time record](docs/defense/TIMELOG.md); it is not folded into the original-submission subtotal above.
