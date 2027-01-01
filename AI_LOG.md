# AI LOG

## How I build with Panky

**I use AI to execute quickly. My responsibility is to frame the right problem, question weak evidence and decide whether the result is worth shipping.**

For this project, Panky was my AI coding partner. We worked through Advanced Voice Mode and the coding workspace: I supplied context and asked connected questions out loud; the agent inspected the repository, proposed decisions, implemented them and returned evidence. I reviewed the running product, challenged what did not make sense and sent it back with concrete corrections.

This was an iterative engineering collaboration, not a single “build me an app” prompt.

## The prompts that changed the result

The prompts below are condensed from the working conversation, not a complete transcript.

### 1. Frame the assignment before writing code

**My direction:** What are they actually asking for? What would exceed that within four hours? Does a frontend help? Use my usual stack, explain whether Redis belongs and identify the decisions the brief deliberately leaves open.

**Agent contribution:** Compare requirements with proposed scope, inspect existing stack conventions and propose a FastAPI monolith with a lightweight embedded UI, native asynchronous scheduling and file-backed persistence.

**Decision:** Keep the system small enough to explain and run with one Docker command. No separate frontend service, database or real messaging integration. Initialize CES inside the repository for continuity.

### 2. Make “reliable” a precise contract

**My questions:** How does idempotency work? Without a database, what survives a restart? What counts as delivery, and what happens when the acknowledgement is lost?

**Agent contribution:** Design stable reservation and delivery identities, a durable outbox and guest inbox, conflict behavior and correlated acknowledgements. Implement and test the protocol.

**Decision:** Retries may repeat transport, but they must not create another visible guest copy. A random confirmation code is for lookup, not deduplication. The application must demonstrate recovery rather than merely describe it.

### 3. Turn a passing demo into a measured engineering case

**My challenge:** Test hundreds of thousands of requests and queued records. Make scale the differentiator—but demonstrate it.

**Agent contribution:** Build bounded load tools, discover that full-file rewrites collapse processing speed, replace them with indexed incremental journals and repeat the complete workload. Investigate uncertain requests by identity before replaying them.

**Evidence:** A separate clean control created 200,000 distinct bookings, persisted 200,000 unique guest copies and recorded 200,000 sender acknowledgements in 631.2 seconds, with no pending work or transport errors. A forced-restart scan verified the identities again. An earlier run's transport errors remain in the evidence; they were not relabeled as a clean run.

### 4. Question work the system should not be doing

**My observation:** Why are attempts increasing while the guest is known to be offline?

**Agent contribution:** Separate waiting for availability from attempting delivery, then verify the behavior under a 200,000-record offline backlog.

**Evidence:** Zero attempts while offline; reconnection delivered and acknowledged the backlog. This improved both the runtime behavior and the explanation shown to the operator.

### 5. Hold the product to a human quality bar

**My review:** The interface looks generic. I cannot tell where to begin. Apply Lazy User First, At a Glance and Non-Tech User Friendly. Make feedback noticeable, explain each scenario and stop repeating the same information.

**Agent contribution:** Rework the visual identity and task hierarchy, then simplify scenarios, notifications, session reset and activity. Follow-up review exposed a stale-cache mismatch, inaccessible booking-reference behavior and a finder that returned text instead of a usable receipt.

**Outcome:** One explicit send action; scenario selection creates nothing; received codes are discoverable and copyable; lookup renders the booking in the existing receipt; resetting the session preserves history and pending work. The agent added browser regressions around those corrections.

## What I delegated—and what I retained

Panky generated and revised application code, styles, tests, load tools and documentation. Bounded auxiliary agents assisted with implementation, visual checks and evidence review; the primary agent integrated and checked their output. The agent ran the recorded automated checks. I do not present that work as unaided, hand-written development.

I retained scope, architecture constraints, the product acceptance bar and final review. My expectation of agent proactivity was explicit: use available context, resolve routine implementation details, investigate failures and continue through end-to-end verification; bring back a real blocker or a reviewable result rather than another permission request.

**CES is my existing framework for preserving AI work context.** It was initialized here and populated as the project evolved; building the framework is not counted as an accomplishment of this challenge. It is not an application dependency.

## What makes this workflow useful

Voice made it practical to give rich context and challenge assumptions in quick succession. Autonomous execution kept implementation moving between reviews. The feedback loop turned specific observations into design changes and regression checks.

The value is not the volume of generated code. It is the combination of **clear direction, proactive execution, measured verification and a human willingness to reject a weak result**. That is the working method this repository demonstrates.

Verification includes 54 unit/integration tests and separate Docker restart and Chromium workflows. Scale evidence and its resource limits are in [SCALING.md](docs/SCALING.md); time accounting is in [TIMELOG.md](TIMELOG.md). These are local simulator results, not a production service or an independent usability certification.

## Second-stage extension

After I recorded the two walkthrough parts, Panky implemented the separate change-1 assignment and drafted the code review and one-page system design. The agent proposed private preparation plus a version-fenced acknowledgement before visible publication, because redirecting an already-sent message after a lost receipt cannot honestly guarantee an old contact saw nothing. Implementation and tests cover contact/channel changes, stale in-flight acknowledgements, publication replay and recovery. A separate domain reviewer checked the cross-component concurrency rules. Provider guidance was checked against official Guesty/Stripe and OWASP documentation for the written review/design. All email/SMS traffic remains synthetic. The original 200k results were not rerun or relabeled as extension performance results.
