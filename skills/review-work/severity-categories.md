# Rate findings by demonstrated impact

For local changes, PRs and combined changes, describe the consequence first. Choose the highest level the evidence supports.

| Severity | Demonstrated impact |
| --- | --- |
| **Critical** | Irreversible data loss, security compromise or catastrophic outage |
| **High** | Violated acceptance criterion, confirmed security defect or material failure of a supported workflow |
| **Medium** | Limited, recoverable defect or concrete maintenance risk with required behavior intact |
| **Low** | Clarity, consistency or presentation issue with no functional impact |

Give each finding a stable ID, `file:line`, affected requirement, evidence, rating rationale and concrete fix. For High or Critical, show an in-scope trigger, expected and actual behavior, and a failing check or specific source trace. For Medium, explain what limits the impact.

Questions, speculative hardening and pending checks stay separate. Zero findings is valid. Ignore author identity, effort spent and pressure to finish. The same evidence and requirements warrant the same rating across rounds.

## Verdict

For PRs and joint reviews, request changes (`REQUEST_CHANGES`) for any confirmed High or Critical finding. Otherwise approve (`APPROVE`) only after all gates pass. Report missing required evidence or unresolved decisions as Comment Only or a private hold. Polish selects advisory fixes separately.
