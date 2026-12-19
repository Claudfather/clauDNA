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

## Round boundary

After required reviewers have returned and the inputs and stable finding IDs
are rechecked, use only their accepted original reports, never the synthesized
view, to establish eligibility. Evaluate first the supported single-rating
dispute, or a convergence decision for an exact optional slate. Do not dispatch
for disputed validity, interacting disputes, incomplete reviews, or missing
evidence. Preserve the existing hold for action-changing disputes if no outcome
can be verified. On a skipped convergence check, keep Polish's ordinary rules.

Before any native call, require a concrete installed runner with independently
verified current authorization, model identity, exact input scope, isolation
and accepted evidence handling, and the approved benchmark qualification for
this exact mode and route. For adjudication require a proven distinct model
or explicit owner consent for the same model on this run. Do not substitute
routes or use the general delegation skill as a fallback. The Python referee
policy does not supply an installed runner or authenticate qualification.
Until that runner and its evidence are available, record a private skipped or
held disposition without launching.

An eligible implementation must bind one durable, exclusive attempt to the
operation, original slice, round and exact input pins, read it back before
dispatch, then reconcile using independently observed terminal evidence. Do
not retry an ambiguous attempt. Apply an outcome only through validated replay
against the current pins and semantic evidence. A lower rating alone cannot
drop required work; if any optional convergence selection loses proof, defer
the whole optional batch and retain required work and independent rechecks.
Referee never approves a round, executes a fix, or resets the review count.
