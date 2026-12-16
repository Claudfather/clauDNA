# Project Mission — clauDNA

## What this project is

clauDNA gives people and their coding agents a shared way to plan, review, ship, and resume software work. One curated source tree packages skills, role definitions, and workflow hooks for Claude Code, Codex, and Cursor. Each host gets its own declared surface. The [generated support table](documentation/guides/PACKAGE_SUPPORT.md#declared-support) describes those surfaces and the evidence each still needs.

The plugin also owns the local state that makes its workflows usable across sessions. That includes the session store, handoffs, selected workflow artifacts, and scoped references. Host-owned transcripts, authentication, settings, memory, and installations stay under their existing owners. Durable reference knowledge belongs in Claudron.

## What it's becoming

A developer should be able to hand an approved plan to another person or agent, recover it after an interruption, and see which conclusions still apply to the exact work under review. A verified correction should improve a repeatable workflow, and a release should let a maintainer see which workflows were observed on that package and host.

## North star

**Make good engineering practice compound across people, sessions, and agent hosts. Every handoff should preserve the decisions, evidence, and lessons that make the next run better.**

## Guiding principles

- **Curated workflows.** Reuse a skill or mode when it can carry the work. Keep selection clear and measure results before expanding the catalog.
- **Continuity with evidence.** Bind plans, checks, and reviews to their inputs. Preserve an uncertain external result until readback settles it. Carry a decision's evidence with the work while preserving the original scope and authority.
- **Explicit host support.** Keep host-specific trust and lifecycle behavior visible. Source checks, package fixtures, native execution, and downstream acceptance each supply their own evidence.
- **Visible version guarantees.** Tie qualified release artifacts to exact bytes, describe what each marketplace resolves, and document changes to stable surfaces. Qualify named readers and recovery when their contracts change.
- **Local workflow state and disclosed integrations.** The plugin requires no separate clauDNA service. Skill observations stay local. Claude Code summaries use Claude by default. Codex sessions have no automatic summary provider. Publication uses the explicitly selected destination, and individual integrations can require their own tools or accounts. The [setup guide](SETUP_GUIDE.md#37-session-store-capture-and-summaries-on-by-default-harvest-opt-in) documents behavior and opt-outs.

## Ecosystem ownership

- **clauDNA** owns engineering workflows, local session continuity, and their authoring, routing, and package checks. It distributes the curated catalog through host marketplaces. Maintainers can also load source locally for development and testing.
- **Claudron** owns durable reference knowledge and the vault contract. clauDNA uses the published interface for capture and recall.
- **Claudlobby** owns fleet composition, permissions, supervision, dispatch, and normalization of native runtime telemetry. It can consume clauDNA's scoped outputs through declared interfaces.
- **Claudosseum** defined the comparative arena and promotion package. Its repository is archived. clauDNA retains the validator and maintainer-reviewed [promotion intake](skills/promotion-intake/SKILL.md). The compatibility observation feed remains local. The release process works without an active arena.

The placement test and approval boundaries live in [CLAUDE.md](CLAUDE.md#ecosystem-boundary). The [storage ownership guide](documentation/guides/STORAGE_OWNERSHIP.md) describes native session ownership, standalone maintainer operations, and compatibility data.

## Current focus

Qualify one interrupted engineering workflow. Start from a selected plan and exact review input. Save the last accepted check, pending decision, and any uncertain external action. Resume on a second supported surface, verify that the evidence still applies, and reconcile the external action before proceeding. Use one sanitized, reviewed correction from the pilot to improve the next run.

Record package and host versions, what actually ran, and any named consumer's result. Preserve the distinction between fixture replay and native workflow, consumer, or recovery acceptance.

## Success measures

- Correct resume rate and time to the first grounded next action after interruption.
- Stale or inaccessible evidence identified before reuse, and duplicate effects during recovery.
- Repeat failures in reviewed scenarios before and after a workflow change.
- Declared host workflows with exact-package acceptance evidence and downstream results where a named reader is involved.
