---
name: review-work
user-invocable: true
description: "Use when reviewing uncommitted changes or pull requests once. For fixes use /claudna:polish. For plans use /claudna:ironclad. Replaces /review-changes, /review-pr."
argument-hint: "[changes|pr|multi-pr] [PR-numbers-or-args] [--private]"
requires:
  - cli: gh
    reason: "PR diff/metadata reads and review submission for the pr and multi-pr modes"
---

# Review Work

> **Codex:** Read `../_shared/codex-tools.md` before following this skill. Apply its tool, root and dispatch mappings throughout.

One engine for code review — `changes`, `pr`, and `multi-pr` as modes over the same verification discipline: evidence before approval, findings ranked by severity, never a rubber stamp.

Read `../_shared/visual-evidence.md` §1 and assess the existing evidence decision
against the change's risk and claims; change it only for a concrete gap or changed
scope/requirements. `none` needs no media packet; screenshots need no video.
For selected media, assess source freshness, behavioral proof and published
rendering/playback as applicable. Follow the mode's provenance gate before executing
app code. Local capture/validation may be ready while PR verification is pending;
report those states separately. Carry the same decision and reuse the packet and
its owner for automatic cleanup, without recapturing by default.

## Mode dispatch

Arguments to dispatch (first token = mode, the rest belong to the mode): $ARGUMENTS

| Mode | When | Depth |
|------|------|-------|
| `changes` | Uncommitted local changes, reviewed before committing | `changes.md` |
| `pr` | One open pull request, reviewed before merging | `pr.md` |
| `multi-pr` | Two or more PRs reviewed in parallel — per-PR verdicts plus cross-PR findings and merge order | `multi-pr.md` |

Read the [severity rubric](severity-categories.md) for every mode. Read only the selected mode's depth file and follow it exactly.

**No mode token → infer only when the signal is unambiguous, rules checked in order — first match wins:**

- Dirty working tree and no PR reference in the request → `changes`.
- Exactly one PR number or URL → `pr`.
- Two or more PR references → `multi-pr`.
- Anything else → print the table above and stop — never ask a blocking question when the table answers it.
- **Headless / non-interactive contexts: the mode token is required** — never inferred.

## Private PR reviews

For `pr` and `multi-pr`, `--private` takes an explicit selection with repo, PR number, base and head commit IDs, plan revision and checks. Never browse, prompt, post or drop an unresolved member. Compare each live base and head to the selection before and after reviewing. A changed or unverifiable input requires a new selection. Return the private report path, digest, verdict, stable finding IDs, verified inputs and actual reviewer completion. A caller can pass the selected report to its assigned fixer through [workflow continuity](../_shared/workflow-continuity.md).

### Private reviewers for Polish

Give every individual and joint reviewer the [severity rubric](severity-categories.md) with the pinned evidence. Omit the round number, target, remaining budget, prior ratings, synthesized prior verdicts and desired verdict from the assignment. Supply prior failure cases without labels for regression checks. Request evidence and a rating for each finding before the independent verdict. Return the original report unchanged. Polish checks the ratings and applies its round policy separately.

On Codex dispatch fresh native workers. On Claude Code or the local Grok Build Agents Window use /claudna:delegate with `provider: codex`, `model: gpt-6.2-sol`, `read_only: true`. Pin one PR per new invocation and give a joint reviewer its own invocation. Serialize delegated calls in the shared slot. Never delegate a second coordinator or ask a worker to spawn reviewers.

For this read-only route the coordinator performs the PR selection, provenance and revision checks. Give the reviewer the complete pinned diff and surrounding context or verified access to them, the review criteria and actual check results. Request a complete private report in its reply. The coordinator saves and validates that report at the assigned path, then returns the usual summary and locator. This replaces parallel dispatch and worker file writes in private PR modes. Hold on an incomplete or truncated report, unavailable evidence, model mismatch or unconfirmed completion. Record the model requested and any independently observed model separately. Inspect and settle each job before crediting its verdict.

When Polish requires independent Sol review, use actual fresh `gpt-6.2-sol` workers, one per PR. Provide the spec, exclusions and verification results with each assignment. Wait for completion. An inline pass cannot satisfy required independence (orchestration guide §14). For shared behavior require a separate **joint** verdict on all pinned diffs and combined checks. Polish owns the joint assignment across repositories. The summary table cannot replace it.

### Assign a private review for Polish

For each enabled initial and follow-up assignment, including joint reviews, supply
a neutral index of pinned source ranges, requirements and observed checks. The
coordinator hashes originals before dispatch. Reviewers cite IDs and precise
ranges for every material trigger and contrary fact. Verify each finer range
against the pinned parent. Keep independent assessments and proposed fixes separate
from quoted facts. Measure the complete serialized assignment, including the index.
If it exceeds Delegate's 64 KiB task limit, use verified read-only access to the
full pinned material for the ordinary reviewer where supported or hold. Never
truncate or grant file access to the [referee](referee.md).

### Finalize a private round for Polish

Polish calls this handoff once after it receives the verified independent
individual and required joint results for an unchanged private round, and only
if no existing hold stops the round. Return the original report locators,
verified digests, completion evidence, pinned inputs, and stable finding IDs
with precise original locations. At the accepted-reader boundary, hash the
exact bytes used to validate each original and derive its verdict and finding
IDs. Preserve that pin in the handoff. Polish checks it before reusing those
same bytes. A later hash of a mutable locator does not establish the pin;
apply existing evidence holds when the original is unverifiable and omit the
optional view if its accepted bytes cannot be established. Keep individual and joint reports distinct;
preserve overlaps, dissent, and verdict disagreements. A missing, failed, or
blocked review remains explicit and cannot be replaced by this handoff.
For an enabled handoff, bind every assigned wait using the parent's
`ReviewWait.from_receipt` in `lib/claudna/referee_workflow.py`. Extend the
private acceptance record with `assignment`, `report_sha256`, `reviewer_model`
and `review_verdict` from the pinned original and independent wait. Parent
acceptance verifies receipt, including a rejection. It confers no PR approval.
Individual reviewers do not run the finalizer or dispatch more work.

When multiple material findings, overlap, or dissent make navigation useful,
the shared coordinator running this finalizer may add one private overview
alongside the bundle. Use only the [shared Synthesize handoff](../ironclad/synthesis-handoff.md),
at most once per logical review round, using its immutable packet and a
verified restricted route.
Skip the overview for a trivial single finding, an incomplete round, or an
unavailable route. No additional review, research, or retry. Show an accepted
view only to the calling session, outside public output or authoritative
review records. Review Work supplies the bundle and optional view; neither
changes the ordinary handoff, verdict, or any fix, fold, referee or approval
decision. Ordinary one-off and public review modes are unchanged.

## Shared support files

The three support files in this skill directory — `review-dimensions.md`, `severity-categories.md`, `red-flags-and-rationalizations.md` — are `pr.md`'s references and are shared by all modes: depth files and their subagents cite them by bare filename (same directory). Only the `pr` and `multi-pr` modes need `gh`; `changes` runs on git alone.

## After the review

For an explicitly transferable tracked local review, run the
[workflow continuity](../_shared/workflow-continuity.md) acceptance checks and
record the parent-bound review in the current owner's artifacts.

Whatever the verdict, if the review surfaced a **reusable lesson** — a non-obvious gotcha, a pattern worth repeating, a mistake worth not repeating — close with a one-line nudge: "worth keeping? `/claudna:capture` distills it into the vault for the next session." Keep it optional and light; skip it when the findings are purely local to this diff.
