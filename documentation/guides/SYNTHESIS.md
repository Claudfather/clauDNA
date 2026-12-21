---
title: "Synthesis in clauDNA workflows"
type: decision
status: ratified
owner: claudna
created: 2026-12-21
---

# Synthesis in clauDNA workflows

A reader should be able to understand the result quickly, check a disputed
point and recover the detail needed to act. Keep the method in
[one shared reference](../../skills/_shared/synthesis.md). The workflow that
gathered the material decides when to use it and what to do with the result.

## What the package does today

In 0.40.0, request [Synthesize](../../skills/synthesize/SKILL.md) explicitly
with a question and selected sources. For example, “From the supplied support
transcript and checkout test results, which failures occur after payment?”
The answer stays in chat. The command reads within the selection and leaves
the sources untouched. The [portable edition](PACKAGE_RELEASE.md#export-portable-skills-for-review)
also requires a direct request.

Ironclad and the private Review Work handoff to Polish currently describe an
[optional separate worker](../../skills/ironclad/synthesis-handoff.md) with
restricted access. Its result cannot change a verdict. The design below
replaces that presentation step with work by the coordinator. The placements,
directory writes and delivery trigger below are approved design decisions.
Publishing this guide does **not** enable them. Check the loaded skill for
the behavior available on a particular host.

## How to integrate the method

In the approved design, standalone Synthesize reads the same reference as
every producer. It owns input selection and output for a direct request.
Within another workflow, that workflow already has the material and owns
the output. Choose its role at the point where it needs the information.

| Role | What the skill owns |
|---|---|
| Produce | When understanding the result requires connecting substantial material, read the shared reference and apply it to the allowed inputs while preparing the existing output. |
| Consume | Start with a relevant existing summary. Open original material for consequential decisions, disputed details and required verification. Continue normally when a summary is absent. |
| Neither | Keep the existing operation. Passing information between agents or saving it creates no obligation to interpret it. |

**For producers**, link directly from the skill and give the agent a concrete
condition, the input it may use and the output it is about to prepare.
Here is how that instruction would read in Review Work.

> When returned reviews describe a shared defect, an incompatible change or
> a dependency between PRs, open and read `../_shared/synthesis.md` before
> writing the cross-PR findings. Apply it only to the returned summaries.
> Keep each PR's verdict, dissent and missing checks visible.

Resolve the path from the file that contains it using the
[shared path rules](../../SKILL_CONTRACT.md#1-directory-layout). The agent
already combining the results reads the method. Avoid a nested slash command,
a separate worker, a copy of the procedure or a dependency on another skill's
private files. Consumers need no reference to the method. The opportunity to
summarize never expands the original assignment.

## Approved placements

These are points within existing work. Skip a simple result that a reader can
already use directly. Each workflow retains its own checks and decisions.

| Workflow | Where the shared method adds value |
|---|---|
| Audit | Use the [lens guidance below](#audit-lenses). Audit validates observations and owns remediation priorities. |
| Investigate App | At step 5, connect the collected traces, logs and symptoms. Keep competing explanations visible and reuse the result in the incident report. |
| Product Vision | Build the capability map at step 3. At step 5, connect related opportunities and feasibility constraints before scoring. |
| Product Enhance | Use available context during reconnaissance. At step 4, group validated problems before drafting proposals. Retain every original requirement. |
| Development Retro | Compare development observations with relevant earlier retrospectives. Record recurring friction, improvements and contrary experience. Deliver triggers the retro when it concludes, including unattended runs. |
| Weigh Development Paths | Consult prior work before comparing options. At step 4, interpret the completed comparison across all seven dimensions. Surface late alternatives without starting another evaluation. |
| Extract System Spec | Organize each substantial area and its subareas, then explain cross-cutting behavior and reconcile the system. Use one document for smaller systems and linked documents for larger ones. Keep the full investigation and independent reviews. |
| Heist | Organize reconnaissance for step 3 and comparisons for step 6. Preserve attribution and the user's ADOPT, ENHANCE or SKIP decision. An adoption proceeds without redesign or a Kindle detour. |
| Kindle | Start with existing context when available. Explore normally when absent. At the end of substantial discovery, bring the research and agreed intent into the specification before presenting it. |
| Forge | Use available research and organize substantial new material before drafting. Give large plans a concise introduction within the plan. Retain implementation steps, acceptance checks and machine-readable handoffs. |
| Ironclad | At phase 7, organize the completed panel's results. Keep the independent implementation-readiness review and every reviewer's evidence, severity and dissent. |
| Review Work | Combine related multi-PR results at step 4. For Polish, summarize a complex private round once, only for the caller, after verifying all required original reports and only if no hold applies. Skip routine reviews. |
| Adversarial Review | At phase 6 of a substantial standalone review, bring the critiques together after all required reviewers finish. As a participant in Ironclad, return the complete assessment and leave panel synthesis to Ironclad. |

### Audit lenses

| When | Lenses and placement |
|---|---|
| During the normal analysis | `access-path` at convergence, `data-model` during mapping, `data-model-redesign` at reconstruction and comparison, `design` during gap analysis, `frontend-perf` after scans and `scale` at report assembly. |
| At two distinct points | `system` at phase 2 for system behavior and phase 5 for validated results. Keep the intervening investigations independent. |
| Only for connected issues | `security` and `tech-debt` after examination, `booby-traps` after a broad sweep, `docs` when comparing a collection and `repo-health` when patterns span repositories. |
| Skip | `cache` already returns a compact assessment. |

### Consumers and exclusions

- **Build** may consult supplied background. Junior engineers joining a project
  must be able to implement with the approved plan, skill pack and target
  codebase alone, even without prior conversations or research. Return missing
  requirements to the owner. Preserve the separate [Build and Weigh decision
  contract](../../skills/_shared/contracts/synthesis-contract.md) for delegated choices.
- **Polish** may use the private summary to locate issues. Original reviews
  govern fixes, disputes and approval. Preserve report identities and joint
  verdicts. A missing review stays missing.
- **Recall** surfaces relevant existing material under its usual trust and
  status rules. Keep visible conflicts unresolved. Retrieval never starts a refresh.
- **Capture, Session, Delegate, Index and Publish** keep their existing roles.
  Deliver coordinates the retrospective. Other operational skills have no
  general synthesis step. **QA remains a separate design decision.**

## Storage and updates

The originating workflow keeps its existing output, privacy and
[storage rules](STORAGE_OWNERSHIP.md#workflow-artifacts-and-explicit-editions).
Reuse its deliverable instead of maintaining a second condensed edition.
For conversation alone, answer in chat.

Under the approved standalone directory design, an explicit request to
synthesize a research directory makes Synthesize responsible for maintaining
`SYNTHESIS.md` there, with optional topic documents in `synthesis/`. This is
the only proposed exception to the usual output location. Preserve original
files and exclude generated summaries from the source material.

On a subsequent request use available changes, such as a Git diff or
user-supplied additions, to focus the update. An edit to punctuation leaves
the answer intact. Removing support for an authentication flow can change
both the sign-in section and the system description. Record the revision
examined when known. Avoid commit watchers, freshness manifests and automatic
invalidation. Disclose incomplete coverage when changes cannot be established.
