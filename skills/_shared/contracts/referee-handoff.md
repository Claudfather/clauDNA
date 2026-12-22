# Private referee handoff

Polish asks one fresh native worker one question after Review Work verifies the
round. Deliver passes the owner's preference. **No route is currently qualified.**
The referee never approves a round, edits files or opens new findings.

| When the answer can change the work | Ask the [referee](../../review-work/referee.md) |
| --- | --- |
| A dispute changes the fix or closure obligation | **Adjudicate** one finding. Rate the supported harm, refute it with positive evidence covering every basis, or hold as inconclusive. |
| Only checkable advisory work remains | **Convergence** asks whether one more round is worth the edits, regression risk and all renewed reviews. Stop or name the smallest useful set of IDs. |

## Before asking

1. Resolve the owner's choice before review. New runs default on. `--no-referee`
   disables both modes. Resume the recorded choice. Legacy resumes without a
   record stay off unless the owner opts in. Use the packaged session store's
   `referee-readiness` with `--resumed`, `--recorded on|off` and `--no-referee`
   as warranted by trusted run state. It reports the preference without launching
   a worker. `runner-unavailable` means no qualified call.
2. Verify all original assignments, completed waits, accepted reports and
   unchanged inputs. Preserve the original verdicts. Honor every affected
   slice's permissions, pins, thresholds, review budget and existing obligations.
   Resolve interrupted work first. An opt-out applies to the whole shared question.
3. Apply ordinary rules to clear cases and mixed work. Resolve material disputes
   in stable ID order, recomputing after each ruling. A lower rating cannot close
   a prior required finding. Reopened defects, repeated required failures,
   insufficient evidence and exhausted allowances keep their ordinary safeguards.

For mixed work, use the [Polish selection rules](../../polish/SKILL.md#review-settings).
Set `Slice.inherited_defaults` only for new slices with verified inherited target
and threshold. Explicit and resumed settings never qualify. Derive
`SlateFinding.scope` from the tested revision and authorized assignments.
Use a repository-qualified PR, owner, code path, check IDs and reviewer IDs.
Mark a Medium `straightforward` only after verifying the whole in-scope change
adds no checks or reviewers to the required fix. Missing proof defers it.
Supply `proof_ready` only for eligible advisory IDs with verified checks.
Mixed work never starts a convergence call.

## One native assignment

Use only a [qualified](../../documentation/guides/REFEREE_VERIFICATION.md)
same-host route with permission for the cost and disclosure. The host must
support a fresh context without inherited conversation, project instructions,
tools or connectors while keeping mandatory protections in place.

| Mode | Claude | Codex |
| --- | --- | --- |
| Adjudicate | Fable, high | `gpt-6.3-astra`, high |
| Convergence | Sonnet, medium | `gpt-6.2-sol`, medium |

Honor model pins. Check the resolved model against all assessors and coordinators.
Same or uncertain model independence in adjudication requires explicit consent
for this run from every affected owner. Record reduced independence. Convergence
allows a fresh instance of the same model.

Use `referee_workflow.run_polish_round` with the trusted coordinator. Reserve
the case once against the original slices, defect, requirement, material
evidence, rubric and mode. For convergence include the full eligible slate and
verified progress. A new round, rewording or handoff cannot buy another attempt.

Send only the exact `assignment` to a fresh worker. It contains the role,
neutral evidence and, for adjudication, the rubric. Omit ratings, arguments,
identities, transcripts and desired answers. Never truncate. Hold if redaction
would change a necessary fact. Match the native spawn and completed wait to the
worker, resolved model and submitted assignment. Recheck pins, permissions,
evidence and the answer independently. Keep the three views, reasons, proposed
fixes and decision in the [private record](polish-result.md#optional-private-referee-record-v1).
No automatic filing or outcome tracking.

## Apply once

- A missing route or inconclusive answer leaves a material dispute on hold.
  For advisories, use the ordinary table only after verified non-submission or
  a settled rejection. Uncertain completion allows readback only. Recover the
  original receipt and unapplied result before resuming. Never retry or vote.
- Stop defers the slate. Continue spends one round on exactly the selected IDs.
  Require a benefit, check and owner for each. If any loses proof, defer the
  whole selection. Unknown progress or a required regression stops extensions.
  Account for each advisory regression against an equal or greater closure
  and require a verified surplus. Recheck dependencies and all affected pins.
- With no edits and a rejection, use the recorded `independent-recheck` decision
  once, including a verified fallback that defers all eligible advisories.
  Require an available slot and permission on every affected slice. Set
  `Slice.verdict_recheck_allowed` false where prohibited. Without a qualifying
  decision, hold. Give fresh independent reviewers identical facts for the
  rejected assignments. Withhold prior opinions and the ruling. Preserve
  unchanged approvals and charge one round per affected slice. A repeated
  rejection or missing approval holds the slice. Never ask the referee again.

## Private inputs and offline checks

Keep original reports and a pinned v1 manifest under the coordinator's private
session artifacts. Include `version` (1), canonical `scope`, original `operation`,
stable `slice` digest, positive `round`, `snapshot` digest and `reports` with relative
`name` and `sha256`. The session store's `referee-round-read` takes `--session`,
`--host`, `--scope`, `--manifest` and `--sha256`. It checks custody only.
Transfer through an authorized successor after the prior owner stops.

For offline policy checks, send one private JSON object on stdin to
`python3 -B -I -S "<plugin-root>/lib/claudna/referee.py"`. Use
`{"op":"classify","state":…}` with verified `SlateState` fields, actual `verdicts`
in place of the approval flag and arrays for collections. For a question include
`projection` with neutral subject, excerpts, required IDs and either `finding_id`
or `advisories`, `closures` and `regressions`. Read `policy` and, when present,
`assignment` and `assignment_sha256`. To check a verified answer, use `op: apply`
with revalidated state, that digest and `reply`. Only include independently
verified `proof_ready` and `refutation_checks` in state. Neither operation grants
permission to dispatch, apply work or approve.
