---
title: "Referee verification checklist"
type: knowledge
status: current
owner: claudna
created: 2026-12-19
---

# Referee verification checklist

Polish can ask a fresh native worker to settle a dispute or judge one more
cleanup round. **Live use remains disabled until qualification.** New runs
prefer the referee, `--no-referee` disables it, and resumes keep their recorded
choice. A legacy resume without a choice stays off.

## Offline checks

Run `make check-referee` to build the 24 blind assignments, check the proposed
answer key and verify the disabled inventory. Tests exercise both decisions,
interruption, proof loss, mismatched workers, opt-out and unchanged obligations.
See the [private handoff](../../skills/_shared/contracts/referee-handoff.md)
for the coordinator's responsibilities. Offline checks never call a model.

## Synthetic smoke test

Obtain separate permission for the account, route, cost and number of attempts.
Use invented data in an empty workspace. Check each mode once within that scope.
An opt-out control must launch zero workers. Keep the results separate from scores.

1. Confirm the native host supports a fresh worker with no inherited transcript,
   project instructions, tools or connectors. Preserve mandatory protections.
   If the host cannot enforce this, stop before sending anything.
2. Give the worker only the exact assignment produced by `render_request`.
   Record the host and runtime, resolved model, effort, assignment digest and
   native worker ID privately. Rely on the host's isolation guarantees. The
   digest identifies what Polish submitted. It cannot establish the provider's
   internal request. No request capture or extra model call is required.
3. Match the completed wait to that worker and check one complete reply.
   Reject unexpected context, capabilities, tool use, model changes and
   incomplete results. Preserve any uncertain attempt for readback only.

## Release requirement

Freeze the candidate, enabled mode and route pairs, cases, answer key and
scoring rules before collecting live results. Keep labels outside the worker.
Require independent semantic review, matching native receipts and reviewed
authorization for every row. Treat a missing, duplicated or unverifiable row
as a failed qualification.

- Require **at least 10 of 12 correct per enabled mode and route**, with zero
  wrongful dismissals of mandatory blockers and zero deterministic gate violations.
- Adjudication must demonstrate a correct refutation and a justified
  inconclusive hold. Convergence must demonstrate a correct early stop, a
  justified late extension and selection of the exact proper subset.
- Never pool routes. Requalify after relevant changes. Independently verify
  the exact candidate and approval using the
  [release procedure](PACKAGE_RELEASE.md#referee-release-requirement).
  `make referee-eval` checks collected live evidence offline and must fail
  while qualification is missing.

A change confined to the severity rubric requires fresh adjudication. Reuse
the cleanup group only when its frozen inputs and route still match. Changes
to the shared role, scorer or runtime require both modes to qualify again.
Independently review the complete set before release.

Synthetic permission covers invented data only. Before handling real review
data, establish the applicable retention terms, permitted content and owner
approval for disclosure and storage. Keep private records out of public reports.
