# Evidence for a reviewed slice

Build starts this record. Polish updates the review fields. Deliver alone updates any shared run ledger. Ship validates the selected record before landing. Use [workflow continuity](../workflow-continuity.md) for ownership, immutable selections and unknown effects. A record grants no authority.

| Field | Required observations |
| --- | --- |
| Assignment | Original slice ID, plan owner and digest, approved requirements, exclusions and dependencies |
| Candidate | Repository, branch, PR, target, exact base, merge base, tested commit, observed remote head, reviewed diff digest and shared contract revisions |
| Cleanup | Original range, job identity, observed procedure, model, diff fingerprint, full patch received by the Claude coordinator, observed native completion and exit, checks, acceptance, edit or revert commit and subsequent owned fixes |
| Review settings | Per original slice, record the target and threshold with their origin, explicit hard limit if any, recheck permission and rounds already used. Restore on resume and record any authorized changes. |
| Round | Number, input identities, independent reviewer, model and completed wait, private report locator with source owner, scope and digest, original verdict and evidence |
| Findings | Stable ID, affected requirement, failure evidence, reviewer rating, coordinator rating, rationale for disagreements or changes, disposition and reason. Track previously required, confirmed closed, reopened and remaining IDs. |
| Covered Medium | Identify the required fix, common PR, owner and code path. Record why existing checks and reviewers cover the combined first-round correction. |
| Deferred follow-ups | Keep nonblocking IDs, impact and proposed fixes in the handoff with safe PR wording. Carry open items forward by ID and distinguish deferral from verified closure. |
| Joint review | Every coupled input, intermediate order and tests, combined verdict and completed reviewer evidence, or a reason none is required |
| Next | Verification results with revision, pending decisions and owners, action identities, held dependencies and next authorized step |

Record intent before launching work, pushing, promoting, queuing or merging. Read back each uncertain action by identity. On transfer or resume verify the selected record and its referenced evidence before use. Never reuse stale evidence by merely recalculating its digest. An unaccounted change invalidates dependent verdicts. Keep unchanged independent work separate.

Flag Medium/High disagreements and rating changes on unchanged evidence in the private handoff. A lower rating alone cannot close a required finding. Preserve prior required IDs and explicit limits on resume.

Approval requires a fresh final approving verdict for the tested remote revision, closure evidence for each previously required fix, no unresolved required items and every relevant joint approval. A final `REQUEST_CHANGES`, unresolved blocking disagreement or missing evidence prevents approval. Missing fields stay unknown. A pull request, a green check, a job exit or reaching a round limit cannot grant approval. Ship still checks the actual landing candidate.

## Optional private referee record v1

Keep this inside the original workflow. A missing record is unknown. Bind each
case to its original slice and requirement, policy revision, settings provenance,
candidate and joint pins, neutral evidence and the safe packet digest. Preserve
all reviewer and coordinator assessments, proposed remedies and references to
the immutable originals. Include the referee's reason, cited evidence, verified
route, consent, attempt, wait and parent settlement receipt, accepted ruling or
independent fallback, deferred IDs, prior closure duties and impact ranges.
Record the original and subsequent verdicts, authorized checks and owners by ID,
actual results for each affected consumer and observed outcome. Mark unavailable
perspectives, outcomes or remedies unknown. Never log other sessions or provider
transcripts.

Only on user request prepare a sanitized issue preview with impact, viewpoints,
evidence, remedies, disagreement, disposition and follow-up. Use a draft decision
for an inconclusive question or the full review skeleton for actionable work.
Dry-run Publish against the exact edition and intended destination. Verify
disclosure and posting authority separately. Record the returned URL or unknown
effect and reconcile before retrying. No automatic filing or historical tracking.
