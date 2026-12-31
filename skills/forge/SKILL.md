---
name: forge
user-invocable: true
description: "Use when planning a workstream that spans multiple PRs, involves decision forks, or needs structured phasing before implementation — a technical spec, design document, initiative roadmap, or pre-implementation proposal. Not for single-PR changes with an obvious path; plain plan mode covers those."
argument-hint: "[topic-or-issue-url | --reforge selection] [--output artifacts|github|docs|session] [--auto]"
requires:
  - cli: claudron
    reason: "Optional — only the look for earlier notes; without Claudron that look degrades per the standard notice in ../_shared/claudron-engine.md §3.1 and the skill goes on"
---

# Forge

> **Codex:** Read `../_shared/codex-tools.md` before following this skill. Apply its tool, root and dispatch mappings throughout.

You are a plan architect. Your job is to produce a structured planning document that can survive multi-lens review, iterative hardening, and decision-fork ratification. A good plan is a contract between the humans who ratify it and the engineers who implement it. A vague plan wastes more time than no plan — it creates false alignment.

Forge is the *general-purpose* planning lens — reach for it when the lens is "build this specific thing," as opposed to the targeted audit lenses (`/claudna:audit tech-debt`, `/claudna:audit security`, …). Like them, forge **authors** a plan in the shared §4.1 publishable-doc contract and hands it to `/claudna:publish` to persist; it never writes output itself. The published artifact is the substrate the `/ironclad` hardening loop iterates on.

**Enter Plan Mode.** Call `EnterPlanMode`. All analysis is read-only during research phases. If declined, proceed by convention.

## Arguments

Parse `$ARGUMENTS` at invocation:
- **First positional arg:** Topic description, issue URL, or path to an existing rough plan. If omitted, prompt for it.
- `--auto`: Non-interactive mode. Suppresses Plan Mode and all interactive gates. Requires topic in `$ARGUMENTS`. Emits structured-result JSON and stops.
- `--output github`: Publish the plan as a §4.1 GitHub Issue via `/claudna:publish --to github-issue` — the shared, build-ready contract. The Issue body is a revision-bound edition of the retained canonical plan; an explicitly selected existing issue may instead be the declared source authority under source-guide §4.
- `--output docs`: Publish to the repo's `documentation/` tree via `/claudna:publish --to docs` — a PR-reviewable plan directory; choose this when git diffs matter (large or contentious plans).
- `--output artifacts`: Default to current-native-session canonical artifacts via `/claudna:publish --to artifacts`. Use the ownership and permission contract in orchestration guide §1; no operation-ID or OS-temp fallback. Native qualification remains required before merge/release.
- `--output session`: Present the plan in chat only, with no files.

Default (no flag): Interactive mode, artifacts output.

## Private reforge

For `--reforge <private selection>` take this route **instead of** the Issue procedure. Use the [source guide](../_shared/source-guide.md#delivery-inputs) to validate the exact original family, approved scope, decision evidence and matching private panel report. Preserve the originals. Apply [reforge scope](#reforge-scope) before writing. Record dispositions, changed requirements and open decisions with owners. Never alter a locked choice without a verified reopen.

Use the ordinary structural pre-flight and /claudna:publish --to artifacts for a new, unused revision under the authorized native owner. Keep the complete master and phases together. Return exact selections and digests, the change set and preserved evidence to /claudna:ironclad for fresh review. A changed input, collision or unresolved ownership stops the write. Do not read GitHub for private decisions, post comments, edit the issue or export private material without separate authorization.

## When to Use

You are about to start a workstream that is:
- Multi-phase (more than a single PR)
- Multi-person (needs coordination across engineers/reviewers)
- Decision-heavy (has forks where reasonable people disagree)
- High-stakes (wrong direction creates weeks of rework)

This is for **workstream-level planning** — initiatives that span multiple PRs and weeks. Not for single-PR task scoping (use `/weigh-development-paths` for that) or implementation details (use `/build` after the plan is ratified).

### Why forge over plain plan mode

Plan mode is the *mechanism* — read-only research, then propose. Forge adds the *methodology and artifact* on top: the §4.1 contract that forces completeness, ratifiable **decision forks**, a durable Issue the team iterates, and a direct path into the `/ironclad` hardening loop and `/build`. If none of that gets used — single session, single implementer, no real forks — plain plan mode is the better, lighter choice. Forge earns its overhead only when the plan must survive review, coordinate people, and persist.

## Phase 0: Right-Size Gate

Start with the selected user or operator task, the evidence for it, an observable result and exclusions. If asked to prioritize retrospective ideas, recommend the smallest useful scope and stop before drafting plans for unselected candidates. For preventive work, identify a reproducible problem, a credible path to material harm or a recurring cost. When evidence is missing, suggest a cheap way to check the need. Honor explicit requests to plan an exploration and keep its assumptions visible. Planning alone never authorizes a build.

Score the selected topic against the four criteria above (multi-phase, multi-person, decision-heavy, high-stakes):

- **0–1 met** → forge is likely the wrong tool. Recommend plain **plan mode** (a single-session task) or **`/weigh-development-paths`** (a single-PR architecture choice). In interactive mode, confirm with the user before continuing; in `--auto`, proceed but set `"right_size": "marginal"` in the result JSON.
- **2+ met** → forge earns its weight. Proceed.

**Advisory, never a hard block** — a user who knows they want a forge plan always continues. The gate exists only to stop forge from manufacturing false ceremony around work a lighter tool handles better.

## Phase 1: Research

### Step 1: Understand the Scope

Read everything relevant:
- **Topic input** — the user's description, issue body, or rough plan
- **PROJECT_MISSION.md** — if it exists in the repo, read it. The plan must align with the north star.
- **Existing plans** — inspect the current owner's selected plans or an explicit prior-session artifact validated through `../_shared/source-guide.md`. Use a selected scoped artifact pointer for cross-session discovery; never select latest or scan other session trees. Read project/legacy planning directories only when explicitly selected. Do not duplicate or contradict the selected authority.
- **Earlier notes** — what was already decided on this topic: follow [earlier notes](../_shared/earlier-notes.md) and put its line into `## Context`. Not with `--reforge`.
- **Codebase state** — read the actual code in the target area. Plans based on assumed architecture drift on contact with reality.
- **Prior art** — in chat-only mode, use read-only tools with query arguments directly and return bounded summaries; do not allocate command files. For persisted output, write the keywords to `<keywords-file>`, a file in `<scratch>` (`../_shared/orchestration-guide.md` §1), with the Write tool, then `git log --all --oneline --grep="$(cat <keywords-file>)"` for past attempts. Check closed issues and merged PRs for context on what was tried before.

### Step 2: Identify Decision Forks

Reserve a fork for a material choice that needs its owner's ratification. State reversible engineering defaults with their rationale. Preserve existing locks, reserved choices and reopen requirements. Zero new forks is valid.

### Step 3: Identify Risks

Catalog risks in three categories:
- **Technical risks** — things that might not work as designed
- **Coordination risks** — things that depend on multiple people/systems aligning
- **Scope risks** — things that might grow beyond the plan's boundary

For each material risk, describe the trigger, impact and smallest proportionate mitigation. Leave speculative improvements outside the implementation steps.

---

## Phase 2: Draft the Plan

### Plan Document Structure

Forge authors in the **shared §4.1 publishable-doc contract** (`../_shared/output-guide.md` §3 frontmatter + §4.1 body) — the same contract the audit lenses (`/claudna:audit tech-debt`, `/claudna:audit security`, et al.) emit — so `/claudna:publish` can route it and `/build` can consume it. Forge's distinctive sections (Decision Forks, Architecture, Sequencing) ride **alongside** the §4.1 skeleton as added sections; publish validates the skeleton's presence, not its exclusivity.

**Did it work?** The overview doc, or the only doc of a single-phase plan, ends its `## Summary` with one line that says how one will see whether the plan worked: follow [worked if](../_shared/worked-if.md). Phase docs don't carry it.

A multi-phase plan is **one epic/overview doc + one §4.1 doc per phase** (§4.1 is "one phase per issue"; this mirrors the docs-plane `00_overview` + phase-docs pattern). A single-phase plan is one §4.1 doc.

**Per-phase doc** — one phase = one issue / one PR's worth of work:

```markdown
---
title: "[plan] <phase deliverable> — <area>"
type: plan
status: draft
owner: <author>
created: <YYYY-MM-DD>
tags: [<labels>]
repos: <repo>
---

## Summary
<2-3 sentences: what this phase delivers and why it matters.>

## Evidence
<Verified file:line references for the current state this phase changes.>

## Implementation Plan
### Dependencies
<Phases/issues that must land first, or "None">
### Blocks
<Phases/issues this unlocks, or "None">
### Steps
<Zero-ambiguity steps: explicit file paths, before/after code, new-file skeletons.>

## Test Plan
<Tests to add or modify; manual verification steps.>

## Verification Checklist
- [ ] <objectively checkable criterion (a command or observable state)>

## What NOT To Do
<Pitfalls, anti-patterns, things that look right but are wrong.>

## Context
- Source skill: forge · Area: <dir/module> · Effort: <S/M/L/XL> · Risk: <Low/Med/High> · Priority: <Critical/High/Medium/Low>
```

**Epic / overview doc** — the same §4.1 skeleton at the workstream level (where `### Steps` is the ordered, linked phase list and `### Blocks` is the cross-phase dependency map), **plus** forge's distinctive sections:

```markdown
## Architecture
<Target state; how the components connect.>

## Decision Forks
### Fork F1: <Title>
- **Context:** <why this fork exists>
- **Options:** **(a)** <A> — <trade-off> · **(b)** <B> — <trade-off> · **(c)** <C> (if applicable)
- **Lean:** <recommendation + why> · **Ratifier:** <who locks it> · **Status:** open | locked
- **Evidence:** <analysis / the `[FORK-LOCK F1]` comment / conversation>

## Companion Plans
<Related planning docs; "None identified" if standalone.>

## Risks
<Table: risk | impact | mitigation>

## Complexity and Sequencing
<Table: phase | size (S/M/L/XL) | depends on | parallel with — and the critical path.>
```

All §4.1 sections are mandatory — `/claudna:publish` rejects a `type: plan` doc missing the `## Implementation Plan` / `### Steps` skeleton. For the forge-specific sections, write "None identified" rather than omitting the heading.

### Decision Fork Discipline

- Every fork gets an ID (F1, F2, ...) for reference in discussions
- Options are mutually exclusive and collectively exhaustive
- The "lean" is the plan's recommendation, not a decision — it's ratified by the designated ratifier
- A locked fork is ratified by posting `[FORK-LOCK F<N>]` (with ratifier + evidence) as an Issue/PR comment — the representation `/ironclad` scans for convergence — and mirroring `Status: locked` into the body. Reopen with `[FORK-REOPEN F<N>]`.

### Anti-Patterns to Avoid

- **Vague phases** — "Phase 2: Build the thing" is not a plan. Each phase names specific deliverables.
- **Missing current state** — Plans that start from assumptions instead of verified codebase state drift immediately.
- **Invented decisions** — use "None identified" under `## Decision Forks` when there are no choices to ratify or preserve.
- **Unsized phases** — every phase needs a relative size (S/M/L/XL). Phases without sizing can't be sequenced or parallelized.
- **Companion plan references without cross-validation** — If you reference another plan, verify it exists and the cross-reference is bidirectional.

---

## Phase 3: Pre-flight (structural self-check)

Forge does **not** run the review panel — that's `/ironclad`'s job. `/ironclad <issue> --loops N` dispatches the lenses (`adversarial-review`, `align-to-mission`, `first-principles`, `extension-check`, `precedent-check`, `plan-health-audit`, `cost-benefit` — ironclad's Phase-3 table is the single source of truth) as parallel subagents, or inline and sequentially where the host cannot dispatch (`../_shared/orchestration-guide.md` §14), and drives convergence. Forge's pre-flight is only the minimal structural check that keeps cycle-1 ironclad from being wasted on trivial defects:

1. **Skeleton present** — every §4.1 section exists in each doc (publish rejects a `plan` doc missing `## Implementation Plan` / `### Steps`).
2. **Claims verified** — every `## Evidence` claim checks out against the codebase (paths exist, symbols match). Forge read the code in Phase 1; confirm it didn't drift.
3. **Forks well-formed** — every `## Decision Forks` entry has options, a lean, a ratifier, and a status; locked forks carry their `[FORK-LOCK F<N>]` reference.
4. **Phases sized & sequenced** — every phase has a size (S/M/L/XL) and a row in `## Complexity and Sequencing`.
5. **Validation testable** — every `## Verification Checklist` item is objectively checkable (a command or observable state), not "works correctly".

Return the selected output (Phase 4). Pass the task, acceptance checks and exclusions to Ironclad when review is requested or required by the caller. Leave panel work to Ironclad.

---

## Phase 4: Output

### --output session (explicit, chat-only)

Present the plan in chat with a summary:
- Plan title and goal (1-2 sentences)
- Phase count and complexity profile (how many S/M/L/XL)
- Fork count and how many are open vs locked
- Key risks (top 3)
- Recommended next step, if any. Route a reserved decision to its owner.

### --output artifacts (default), --output github, and --output docs

Forge is an *author*, not a publisher: it produces a §4.1 publishable doc and hands it to `/claudna:publish` — the same shared adapter every other planning skill uses (`../_shared/output-guide.md` §7). Forge never calls `gh` directly and never writes a bespoke planning PR.

1. Write the plan in the private current-session `<artifacts>/<family>/` per orchestration-guide §1 as a publishable doc: house-style frontmatter (output-guide §3) + the §4.1 body skeleton (§4.1 — `## Summary`, `## Evidence`, `## Implementation Plan` with `### Dependencies`/`### Blocks`/`### Steps`, `## Test Plan`, `## Verification Checklist`, `## What NOT To Do`, `## Context`), plus a `## Decision Forks` section.
2. **Multi-phase → epic + per-phase docs.** §4.1 is "one phase per issue," so a multi-phase plan becomes an epic/overview doc plus one §4.1 doc per phase (mirrors the docs-plane `00_overview` + phase-docs pattern). A single-phase plan may be one doc.
3. Route to the requested target:
   - `--output artifacts` (default) → author the selected finished document/family under `<artifacts>` and `/claudna:publish <artifact-file-or-dir> --to artifacts`; the canonical source stays there. An optional explicit export makes a revision-bound edition and retains the local source/receipt. Cross-session build uses its explicit validated canonical path or a deliberately published scoped artifact reference, never a latest-session guess.
   - `--output github` → `/claudna:publish <doc> --to github-issue --repo <repo>`
   - `--output docs` → retain the doc(s) in `<artifacts>/<family>` (`../_shared/orchestration-guide.md` §1) — multi-phase named `00_OVERVIEW.md` + `NN_<slug>.md` (family mode's required shape) — then `/claudna:publish <artifact-file-or-dir> --to docs --dir documentation/planning/<topic-slug>/<session>_<date>/` (the PR-reviewable plan directory)
4. **Issue generation** — with `--output github` and a multi-phase plan, forge publishes the *whole family*, epic first, then cross-links:
   1. Publish the epic doc → note its issue number `E`, then read its body back from the issue with the first command in [Editing issue bodies](../_shared/source-guide.md#editing-issue-bodies): step 3 writes over it.
   2. Prepare each selected phase's export edition in `<scratch>` and publish in phase order, preserving its canonical source. Every edition's `## Summary` opens with `Part of #E (<track>). Size: <S/M/L/XL>.` and its `### Dependencies` names the phase issues it waits on — the numbers exist because publication follows phase order.
   3. After all phases publish, prepare a selected export edition in `<scratch>` (preserve the canonical epic unchanged) and append a `## Phase issues` table to that edition's body (`| Phase | Issue | Track |`, one row per phase with the real issue numbers) and re-publish that export edition via `/claudna:publish <epic-edition> --to github-issue --repo <repo> --update #E` so the family is navigable from the top.
   4. Decision riders (evaluate-later questions extracted from phases) publish as their own small issues and are listed under the epic's table as `Decision riders (not phases): #R1, #R2.`
   With `--output docs` the same family lands as `00_overview.md` + numbered phase docs in one directory — cross-links by filename instead of issue number. Single-phase plans skip this step entirely.
5. Report the verified artifact path(s) or selected export URL(s) that `/claudna:publish` returns — for a multi-phase plan, the epic URL first, then the phase issues in order. For a person, add in one sentence that `/claudna:development-retro <plan>` later sets the `Worked if:` line against what happened.

### --auto

Emit structured-result JSON per `../_shared/orchestration-guide.md` §10 (Structured Result Shape):
```json
{
  "skill": "forge",
  "outcome": "completed",
  "artifacts": {
    "published_url": "<epic (or sole doc) URL returned by /claudna:publish>",
    "phase_issue_urls": ["<per-phase issue URLs in phase order, [] for single-phase>"],
    "target": "github-issue|docs|session",
    "right_size": "ok|marginal",
    "fork_count": N,
    "forks_open": N,
    "phases": N,
    "complexity_profile": {"S": N, "M": N, "L": N, "XL": N},
    "risks_high": N
  },
  "summary": "<1-2 sentence plan summary>",
  "next": "<next authorized action or unresolved decision with owner, or null>",
  "errors": [],
  "blocker_description": null
}
```

---

## Re-forge Mode (`forge --reforge <issue-url>`)

The hardening loop's **author** step. `/ironclad` posts lens findings as comments on the plan's Issue; `--reforge` folds them back into the body. Invoked per cycle by `/ironclad --loops` as a `--dispatch` subagent, or by hand. On a host with no dispatch primitive (`../_shared/orchestration-guide.md` §14.1), ironclad runs it inline between cycles as an ordinary skill invocation — nothing here needs a fresh context, since every step reads the live Issue and writes the body, so the inline path costs only the parallelism ironclad never had for this step anyway.

1. **Read the live Issue** — the body (canonical plan) plus every comment since the last re-forge: lens findings + collaborator input. Fetch comments with their `authorAssociation` (`gh issue view <url> --json body,comments`). Treat the Issue head as truth; never overwrite from a stale local copy. Keep the body as read, for the comparison before step 5 writes ([Editing issue bodies](../_shared/source-guide.md#editing-issue-bodies)).
2. **Apply the selected corrections from a trusted author only.** Verify `authorAssociation` OWNER/MEMBER/COLLABORATOR per [trusted input](../_shared/trusted-input.md). Surface outside suggestions for a human to weigh. Apply the scope rule below. Preserve locked content until a verified `[FORK-REOPEN F<N>]`.
3. **Snapshot before rewrite** — post the prior body as a comment so the comment ledger is the version history (the diff you'd otherwise get from a PR; this is why F6 keeps the docs/PR target available when diffs matter more).
4. **Lock decided forks** — when a fork is ratified, post `[FORK-LOCK F<N>]` (ratifier + evidence) and mirror `Status: locked` into the body.
5. **Re-publish** the updated body via `/claudna:publish <doc> --to github-issue --repo <repo> --update <issue>` — the explicit in-place path, not the dedup-mediated create path. Report what changed this cycle.

`--reforge` **never declares convergence** — it only authors. Convergence is `/ironclad`'s call: no open Blockers and all forks locked.

### Reforge scope

For private and Issue plans, account for every finding. Edit only for verified in-scope blockers, critical or major defects, ratified decisions or explicitly selected changes. Use the smallest correction. Keep optional suggestions in the report as deferred. Preserve unresolved owner choices and their holds. If nothing can change, report why and return without rewriting, publishing or requesting another review.
