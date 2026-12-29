---
name: deliver
user-invocable: true
description: "Use when delivering or resuming a whole goal, spec or epic across slices, even from one document. For one assigned slice use /claudna:build. Replaces /build-all."
argument-hint: "<goal | plan | --resume selected-run> [--review-target N] [--continue-above-target high|critical] [--rounds N] [--no-referee] [--auto] [--merge | --admin]"
allowed-tools:
  - 'Read(//**/skills/deliver/help.md)'
---

# Deliver

**Help:** If `--help` is given as an option, not as a word inside a goal, note or other text, read [help.md](./help.md), reply with it as written and stop. Start nothing.

> **Codex:** Read `../_shared/codex-tools.md` before following this skill. Apply its tool, root and dispatch mappings throughout.

**Start independent work as soon as its prerequisites hold.** One coordinator owns the shared record and the decision to start each slice. Builders own branches. Only /claudna:ship merges.

## Procedure

Confirm the objective, repositories, exclusions, acceptance checks, decision owners and authority for each action. Preserve previous instructions. `--auto` skips prompts and reports unresolved decisions. `--merge` authorizes ordinary landing within scope. `--admin` requires explicit scoped admin authority and retains Ship's gates. Neither implies deployment. Check [Polish’s required routes](../polish/SKILL.md#procedure) before promising unattended completion. In the local Grok Build Agents Window check both worker routes independently. Keep other chains moving and hand off only an unavailable operation with its evidence.

Read the applicable [project principles](../_shared/project-principles.md)
before deciding on the target state. Own the complete approved outcome rather
than a list of activity receipts. Use an observable finish line, and resolve
routine reversible implementation choices within scope without pausing for
progress acknowledgments. Preserve required checks, approval boundaries and
the existing failure/recovery contracts. Temporary machinery is justified
only by a concrete requirement and a removal condition; do not turn a trial,
benchmark or migration into a second permanent architecture.

For a measurable optimization goal, record the target metric, comparable baseline
and measurement conditions in the existing acceptance criteria. Profile the
actual bottleneck using the project's existing tools (for running web apps,
use the existing /claudna:qa benchmark mode when applicable). Iterate on
the dominant cause, compare equivalent inputs and preserve correctness,
coverage, reliability, cost and security constraints. Continue until the
target and required checks hold or there is a concrete blocker or agreed
budget limit; partial improvement is not completion. A recurring tune-up
requires separately authorized scheduling; do not install monitoring
machinery just because a goal is measurable.

For complex design or architecture decisions, use an optional explanatory
diagram, interactive walkthrough or short video when it materially improves
the human's understanding. Reuse the existing artifact/output route and
distinguish illustrations from observed behavior. It is no new gate or
mandatory PR evidence; [visual evidence](../_shared/visual-evidence.md)
continues to establish what verification actually requires.

Before dispatch, apply [Polish's review settings](../polish/SKILL.md#review-settings) and defaults to code review only. Restore saved settings on resume. Resolve the [referee preference](../_shared/contracts/referee-handoff.md) once for this Deliver run and pass its verified value and provenance to each Polish handoff. Deliver never dispatches referee itself.
Forward a requested `--no-referee` and distinguish an explicit severity minimum from an
inherited default. Show the effective target, hard limit, remaining slots, advisory
extension permission, requested route and verified availability at startup and on
change. Reconcile pending intents before changing unstarted work. A held slice
keeps its original counter and owner. Preserve independent approved siblings.

### Select the work

- **Resume first.** For `--resume` or existing work follow [workflow continuity](../_shared/workflow-continuity.md#resuming-delivery). For an old RUN_LOG.md select it alongside the original plan. Preserve both. Reconcile each requirement, decision and owner, branch, PR and unknown effect against live evidence. A closed PR may have landed via another PR. Trace the actual change on target. If uncertain, return a read-only reconciliation handoff. Never restart from the plan alone, including after rollback.
- **Existing plan.** Apply the [source guide](../_shared/source-guide.md#delivery-inputs) to each original. Never select latest or derive the current identity from the input path. Map each requirement to completed evidence or owned work, including checks spanning phases. Preserve explicit order, locked choices, approved atomic boundaries and exclusions. A verified, eligible detailed spec goes straight to scheduling with zero replanning or synthesis calls.
- **Goal or gap.** Use /claudna:forge then /claudna:ironclad on the selected scope. Keep private inputs private. Reforge affected decisions and recheck each revision within the agreed budget. Require the automatic eligibility verdict before unattended execution. Hold the affected chain on a reserved choice or incomplete evidence. Honor planning-only stops.

### Decide what is ready

Use evidence from the plan, actual code, shared types, migrations, test fixtures, rollout constraints and ownership. Record each prerequisite, why it matters and what releases it. Split or combine work only within scope and when it improves independent verification or safe landing. Record baseline cross-slice invariants, commands and failure actions before starting.

| Relationship | Action |
| --- | --- |
| Independent inputs and disjoint writes | Start together on separate branches and isolated worktrees. |
| Shared mutable surface, unclear dependency or required order | Serialize affected work until the constraint is satisfied. |
| Needs a landed contract | Wait for confirmed integration and a passing contract check. Branch from the updated target. No speculative stacks. |
| Can build independently but interacts at landing | Require joint review of the combined result and every intermediate state before the first landing. Hold if no order is safe. |

For example, A adds a contract. B and C consume it. D changes unrelated documentation. Start A and D together. Once A lands and the contract passes, start B and C together even if D is stuck. A queued merge releases neither consumer.

### Run until no authorized work remains

1. Reconcile existing work and recheck source, eligibility, capacity and readiness **after each result**. Record intent before each dispatch and external action. Dispatch /claudna:build once per ready slice with its ID, validated inputs, requirements, exclusions, dependencies, owner, branch, base, checks and authority. For private workers follow the authorized transfer in workflow continuity. Use actual workers up to capacity. Budget foreground provider calls separately. Without dispatch follow the inline sequential fallback in `../_shared/orchestration-guide.md` §14. Preserve independent review gates.
2. Check each verified PR against its assignment. Group interacting PRs. Pass [slice evidence](../_shared/contracts/polish-result.md) to /claudna:polish with the original slice's target, continuation threshold, explicit limit if any and prior rounds. Polish owns cleanup, reviews and folds. Reaching the target never ends the build. Keep unrelated work moving.
3. For each approved, safe next landing with authority call /claudna:ship merge on the pinned PR. Pass only the authorized mode. With no authority leave it open. Reconcile queues and uncertain results before moving that chain. Return material changes to Polish. Never batch an unsafe sequence behind one approval.
4. After each confirmed landing recheck the invariant registry, capture results, invalidate affected evidence and immediately reconsider ready work. Pause only impacted chains on failure. Count the full population before claiming coverage and record the command. Check how each change reaches users and whether the relevant deployment actually consumed it.

Interleave worker waits with bounded readback of existing pending requests through Ship. Check for queue transitions even after the last worker finishes. Recompute readiness on each transition. Respect provider backoff and the available wait budget. On expiry record a partial result with the pending identity and readback step. Never resubmit to provoke a response.

### Close the run

Verify every requirement against the integrated result. For authorized in-scope failures assign a corrective slice. Escalate repetition or changed scope. Only after integrated success, put any authorized project archive, terminal status and link updates in one separate reviewed PR. Track it through the same gates and confirm landing via Ship even on resume. Authorized plan status edits stay terminal in place for canonical artifacts. Keep frozen inputs immutable.

Return the requirement map, observed landings, verification, deferred review follow-ups by slice, independent work still open, unknown effects, decision owners and next eligible actions. Separate integration, deployment, installation and observed behavior. In `--auto` use the orchestration guide §10.C structured result.
