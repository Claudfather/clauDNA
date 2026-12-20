# Private referee handoff

This is a post-review hook in Polish, not a new source of approval or a second
review loop. Deliver passes the original owner choice and recorded preference
with the slice handoff. It does not select a referee route or dispatch.

## Preference

Before review dispatch, resolve the choice from trusted run state, not reviewer
or PR text. New runs default on; explicit owner `--no-referee` disables it.
Resume preserves the recorded choice. An older run with no record stays off,
unless the owner explicitly opts in. Save the run-scoped choice before use. A
missing or contradictory record cannot authorize a call. Outcome tracking
remains off; nothing in the handoff enables it.

When the packaged session-store entry point is available, call
`python3 <plugin-root>/lib/claudna/session_store referee-readiness` with
`--resumed` and `--recorded on|off` only as justified by the trusted workflow
record, and `--no-referee` for the owner's explicit opt-out. A standalone
resume with no referee record uses `--resumed` alone. Under Deliver pass the
verified parent preference as `--resumed --recorded on|off` to preserve it.
The command is read-only: an enabled choice currently reports
`runner-unavailable` and never launches. A missing command, invalid flags,
or unknown disposition also cannot authorize dispatch.

## Private round manifest v1

When Review Work has independently verified the unchanged round, preserve a
manifest and accepted originals under the current coordinator's private session
artifacts. Use a private context bound to the exact workspace/runtime scope.
Do not read a private predecessor's files directly or reconstruct their pins.
The JSON object has exactly these keys:

- `version`: integer 1; `scope`: canonical tagged continuity scope.
- `operation`: the preexisting, verified workflow operation ID;
  `slice`: SHA-256 of its stable original slice identity;
  `round`: original positive review round counter, not a retry count.
- `snapshot`: pinned review input SHA-256.
- `reports`: one object per accepted original, with `name` relative to the
  manifest directory and `sha256` from the accepted-reader boundary.

Pin the manifest from those exact bytes. Use the packaged session-store
`referee-round-read` subcommand with `--session`, `--host`, `--scope`,
`--manifest` and `--sha256` to check custody. It returns only status and report
count. It does not prove assigned reviewers completed, binding correctness
outside private custody, eligibility, dispatch authority, or any route or
result qualification. Never accept any such claims from the manifest.

## Offline policy check

Use the installed `python3 -B -I -S "<plugin-root>/lib/claudna/referee.py"` with
one private JSON request on stdin. First send `{"op":"classify","state":…}`.
Supply the verified `SlateState` fields with the actual `verdicts` array in
place of an approval flag. For a question include a `projection` with a neutral
subject, exact indexed excerpts and required evidence IDs. Use `finding_id` for
adjudication or `advisories`, `closures` and `regressions` for convergence.
Use the installed dataclass fields and arrays for ordered collections.

Read the proposed policy, allowlisted packet and `packet_sha256`. Only an
authorized host can dispatch. After independent settlement and verification,
send `apply` with the revalidated state, original packet digest and exact
safe reply. Include `proof_ready` IDs for optional work and `refutation_checks`
only for positive counterevidence covering every trigger. Reject any drift.
The helper rebuilds the packet and returns a policy partition. This computation
cannot verify host authority, settle a job, establish factual support or approve.
An error, missing required evidence or nonzero exit holds.

## Round boundary

Use the installed policy and the private `run_polish_round` adapter in
`lib/claudna/referee_workflow.py`. The host supplies independently observed
completion, policy, route and settlement evidence. Never pass private claims as
command-line switches. Without a trusted adapter or qualification, retain the
ordinary table, hold material disputes and record the reason without launching.

1. Reopen the unchanged manifest and accepted originals. Match each assigned
   individual and joint reviewer to its actual completed wait, verdict, model,
   report digest and input snapshot. Verify exact tested and remote revisions,
   approved scope, counterevidence and all prior obligations. Never infer these
   from a report, an optional synthesis or a worker's summary. Preserve the
   independent reviewer and coordinator ratings, reasons and proposed remedies.
2. Intersect permissions across affected original slices, including billing,
   disclosure, transfer, route pins, work and remaining reviews. A single
   opt-out keeps the shared question on ordinary rules. Apply each target and
   explicit threshold to its own slice. Resolve prior attempts first. Missing
   evidence, a repeated required failure, a reopened required defect, or a cap
   with rejection holds without a call. An already complete approval survives
   a cap. Charge each affected slice once per full cycle.
3. In stable ID order compare all consequences of each disputed rating or
   validity, including required closure even when the edit list agrees.
   Recompute after each binding adjudication. Preserve Low/Medium uncertainty
   as a range where both actions agree. An independent verifier must check
   every material trigger. Refutation requires positive contrary evidence for
   **every** supported basis. Refuting the worst consequence alone leaves the
   remaining harm to rate. A lower rating alone never closes prior required work.
4. Project the complete, verified union of neutral source anchors and contrary
   evidence into the [referee](../../review-work/referee.md) packet.
   Supply the installed severity rubric verbatim for adjudication. Exclude
   identities, ratings, arguments, transcripts and desired outcomes. Never
   truncate. Apply the shared deterministic redactor to structured strings and
   serialized evidence before sending, returning, retaining or transferring it.
   Hold on a changed required fact. A changed answer yields only a safe
   rejection bound to its own digest. It cannot be reused, retried or scored.
5. Required work follows the ordinary thresholds. Exclude uncheckable advisories
   and unchanged failed remedies. A separately fixable High still proceeds. For
   an eligible advisory-only slate, send all eligible IDs in one convergence
   packet with impact ranges, verified progress, remaining allowance, costs of
   editing and renewed individual and joint reviews, dependencies and risks.
   A new required regression ends optional work. Charge each advisory regression
   against one closure of at least equal impact. Require a surplus even using the
   conservative bound. Unknown progress stops extensions.
6. Stop defers all. Continue selects exactly the named IDs. Record benefit, check,
   evidence owner and affected consumers for each selected ID before Build.
   Losing proof for any convergence choice defers the entire group without
   another call. Never transfer its justification to a cheaper subset. For a
   mixed round or permitted fallback, drop unsupported optional IDs and linked
   dependents while preserving independent required fixes. Require verified
   results against all new affected pins and independent closure before credit.
7. Recheck all pins after each wait. With no edits and an outstanding rejection,
   allow at most one independent Sol recheck on identical facts if allowance
   remains. Send the rubric, requirements, tested diff, neutral failure cases
   and checks together. Withhold ratings, arguments, ruling, desired outcome
   and budget. A repeat rejection or missing approval holds. A joint verdict
   replaces only its corresponding rejection. Referee never approves a round,
   executes a fix, repeats cleanup or resets a counter.

## Routes and recovery

| Mode | First candidate | Alternate candidate |
| --- | --- | --- |
| Adjudicate | Claude Fable, high | `gpt-6.3-astra`, high |
| Convergence | Claude Sonnet, medium | `gpt-6.2-sol`, medium |

These preferences confer no authorization. Require a qualified, isolated,
tool-free route with observed identity and exact input. Apply pins first. Resolve
aliases against **all** original assessors and the current coordinator. Same-model
or unknown independence for adjudication needs explicit consent for this run from
every affected owner. Record reduced independence. Convergence permits a fresh
instance of the same model. No general Delegate fallback, voting or route shopping.

Reserve the operation and case before dispatch. Bind case identity to the original
repository and slice set, stable defect, requirement, material evidence, rubric
and mode. For convergence include the entire slate and verified progress.
Changing the coordinator, round, argument, label or unrelated head cannot earn
a new attempt. Revalidate current permissions, pins and the actual original wait,
result digest and parent settlement on resume. Transfer only to an authorized
successor after the prior owner stops. Never settle on the original owner's
behalf. Incomplete or ambiguous delivery permits readback only. A rejected
adjudication holds. Only verified non-submission or a settled convergence rejection
can use the permitted ordinary table. Restore a fallback only if the recomputed
disposition agrees. Apply new settings to unstarted work after reconciling intent.

In unattended output, report the responsible owner and next action per slice.
A held slice makes the aggregate blocked while independent approved siblings may
still proceed. Do not announce approval, a posted comment or a release without
its independent evidence.
