# Rate findings by demonstrated impact

Use the same scale for local changes, individual PRs and combined changes. Describe the failure and affected users or data before assigning a rating. Choose the highest level supported by the evidence.

| Severity | Impact in scope | Example |
| --- | --- | --- |
| **Critical** | Irreversible data loss, security compromise or catastrophic outage | Saving one record destroys unrelated records with no recovery path. |
| **High** | Broken mandatory requirement, confirmed security defect or material failure of a supported workflow | A supported import silently omits valid rows. |
| **Medium** | Limited, recoverable defect or concrete maintenance risk with the required behavior intact | A failed optional preview needs a manual refresh. The import still succeeds. |
| **Low** | Local clarity, consistency or presentation issue with no functional impact | The preview uses inconsistent capitalization. |

Give each finding a stable ID, `file:line`, affected behavior or requirement, evidence, consequence, rating rationale and concrete fix. For High or Critical, show a reachable in-scope trigger, expected and actual behavior, and a failing check or a specific source trace. Explain what makes the impact material. For Medium, explain what limits the impact. A confirmed security defect or violated acceptance criterion is at least High.

Questions, speculative hardening and outstanding checks go in separate notes. A hypothetical worst case cannot justify High. Missing required evidence still prevents approval. Ignore author identity, effort spent, review history and pressure to finish. The same facts warrant the same rating across rounds.

## Verdict

For PRs and joint reviews, return Request Changes (`REQUEST_CHANGES`) for confirmed High or Critical findings. With only Medium, Low or no findings, return Approve (`APPROVE`) only after all review gates pass. If evidence is incomplete or a decision is unresolved, withhold approval and report the gap (Comment Only or private hold). Preserve any known required findings. Polish decides which advisory fixes to pursue.
