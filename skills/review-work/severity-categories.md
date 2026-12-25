# Rate findings by demonstrated impact

For local changes, PRs and combined changes, describe the consequence first. Choose the highest level the evidence supports.

| Severity | Demonstrated impact |
| --- | --- |
| **Critical** | Irreversible data loss, security compromise or catastrophic outage |
| **High** | Violated acceptance criterion, confirmed security defect or material failure of a supported workflow |
| **Medium** | Limited, recoverable defect or concrete maintenance risk with required behavior intact |
| **Low** | Clarity, consistency or presentation issue with no functional impact |

An unnecessary action changes what the user must do. Rate a demonstrated extra step, such as repeating an acknowledgement, **Medium** when the workflow still succeeds and no greater harm is shown. Meeting the acceptance criteria can rule out a more serious failure while leaving that friction intact. A purely visual discrepancy that leaves the interaction unchanged is **Low**.

When adjudicating from indexed evidence, cite the IDs that establish each material trigger, the behavior of each relevant path or participant, and the observed outcome. For a refutation, include the evidence that rules out each alleged failure, even when the final state looks correct.

Give each finding a stable ID, `file:line`, affected requirement, evidence, rating rationale and concrete fix. For High or Critical, show an in-scope trigger, expected and actual behavior, and a failing check or specific source trace. For Medium, explain what limits the impact.

Questions, speculative hardening and pending checks stay separate. Zero findings is valid. Ignore author identity, effort spent and pressure to finish. The same evidence and requirements warrant the same rating across rounds.

## Earlier findings

The outcome of an earlier finding is not a severity and adds no table row. A still-open finding takes its level from the table on the evidence at the current head, and counts toward the verdict. Fixed, rebutted and settled findings do not count, and a rebuttal needs a concrete citation, not an assertion.

## Verdict

For PRs and joint reviews, request changes (`REQUEST_CHANGES`) for any confirmed High or Critical finding. Otherwise approve (`APPROVE`) only after all gates pass. Report missing required evidence or unresolved decisions as Comment Only or a private hold. Polish selects advisory fixes separately.
