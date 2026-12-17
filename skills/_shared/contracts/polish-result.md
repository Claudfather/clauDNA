# Evidence for a reviewed slice

Build starts this record. Polish updates the review fields. Deliver alone updates any shared run ledger. Ship validates the selected record before landing. Use [workflow continuity](../workflow-continuity.md) for ownership, immutable selections and unknown effects. A record grants no authority.

| Field | Required observations |
| --- | --- |
| Assignment | Original slice ID, plan owner and digest, approved requirements, exclusions and dependencies |
| Candidate | Repository, branch, PR, target, exact base, merge base, tested commit, observed remote head, reviewed diff digest and shared contract revisions |
| Cleanup | Original range, job identity, observed procedure, model, diff fingerprint, full patch supplied to each reviewer, four reviewer completions, observed exit, checks, acceptance, edit or revert commit and subsequent owned fixes |
| Review settings | Per original slice, record the target, continuation threshold, explicit hard limit if any and rounds already used. Restore on resume and record any authorized changes. |
| Round | Number, input identities, independent reviewer, model and completed wait, private report locator with source owner, scope and digest, original verdict and evidence |
| Findings | Stable ID, affected requirement, failure evidence, reviewer rating, coordinator rating, rationale for disagreements or changes, disposition and reason. Track previously required, confirmed closed, reopened and remaining IDs. |
| Deferred follow-ups | Keep nonblocking IDs, impact and proposed fixes in the handoff with safe PR wording. Carry open items forward by ID and distinguish deferral from verified closure. |
| Joint review | Every coupled input, intermediate order and tests, combined verdict and completed reviewer evidence, or a reason none is required |
| Next | Verification results with revision, pending decisions and owners, action identities, held dependencies and next authorized step |

Record intent before launching work, pushing, promoting, queuing or merging. Read back each uncertain action by identity. On transfer or resume verify the selected record and its referenced evidence before use. Never reuse stale evidence by merely recalculating its digest. An unaccounted change invalidates dependent verdicts. Keep unchanged independent work separate.

Apply the [severity rubric](../../review-work/severity-categories.md) and [round policy](../../polish/SKILL.md#review-loop) to individual and joint evidence. High and Critical remain required at every round. A lower rating alone cannot close a previously required finding. Preserve earlier required IDs and explicit limits when resuming older records.

In the private handoff, flag disagreements across the Medium/High boundary in either direction and any changed rating on unchanged evidence. To audit calibration, sample both deferred and required cases. Have an independent maintainer rate those same cases with author, round and prior labels hidden. Count overratings and underratings separately. Agreement alone cannot rule out shared bias.

Approval requires a fresh final approving verdict for the tested remote revision, closure evidence for each previously required fix, no unresolved required items and every relevant joint approval. A final `REQUEST_CHANGES`, unresolved blocking disagreement or missing evidence prevents approval. Missing fields stay unknown. A pull request, a green check, a job exit or reaching a round limit cannot grant approval. Ship still checks the actual landing candidate.
