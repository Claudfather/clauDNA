---
name: audit
user-invocable: true
description: "Use for codebase audits — security vulnerabilities, technical debt, stale documentation, visual and UX design, frontend performance (janky scroll, slow loads), cross-cutting interfaces, data model fit and redesign, scale/throughput and multi-tenant isolation, birds-eye repositories, whole-system comprehension, decaying safeguards and operational footguns, and prompt-cache efficiency."
argument-hint: "[security|tech-debt|deps|docs|design|access-path|data-model|data-model-redesign|frontend-perf|repo-health|system|cache|scale|booby-traps] [--auto] [--map] [--output artifacts|session|github|docs] [focus]"
requires:
  - cli: gh
    reason: "GitHub CLI for --output github issue filing (via publish), the look at closed issues before it, who can read a kept list, and the repo-health lens's PR/CI listing"
  - cli: claudron
    reason: "Optional — an audit looks for the list the last one kept, and the `system` lens for a kept first map, and keeps or renews them in the vault; without it they go to documentation/ or are not kept"
---

# Audit

> **Codex:** Read `../_shared/codex-tools.md` before following this skill. Apply its tool, root and dispatch mappings throughout.

One engine for codebase audits — concern lenses as verb modes. Shared behavior (arguments, output routing, autonomous mode, orchestration) lives in `../_shared/audit-lens-contract.md`; this file supplies only the lens table and dispatch rules.

## Lens dispatch (contract §2, §4)

Arguments to dispatch (first token = lens, the rest belong to the lens): $ARGUMENTS

No lens token → infer only when the request wording is unambiguous (e.g. "check for security vulnerabilities" → `security`); otherwise print this table and stop — never ask a blocking question when the table answers it. Headless contexts require the lens token.

| Lens | When | Auto | Depth |
|------|------|------|-------|
| `security` | Security vulnerabilities — injection, auth/authz flaws, secrets exposure, unsafe dependencies | yes | `security/security.md` |
| `tech-debt` | Technical debt — duplication, dead code, fragile modules, outdated patterns | yes | `tech-debt/tech-debt.md` |
| `deps` | Which packages are old, and what of it matters — versions without support, jumps that can break something, small raises to take together | yes | `deps/deps.md` |
| `booby-traps` | Decaying safeguards and operational footguns — lapsed exemptions, person dependence, unconsumed outputs, drifting registries, hidden blast radius | yes | `booby-traps/booby-traps.md` |
| `docs` | Project documentation stale, inaccurate, or incomplete vs the codebase | yes | `docs/docs.md` |
| `design` | Visual and UX audit of a deployed app — spacing, typography, flows, accessibility | no | `design/design.md` |
| `access-path` | Interfaces (API, CLI, Slack, MCP, SDK, workers) enforcing cross-cutting concerns consistently, at the right layer | yes | `access-path/access-path.md` |
| `data-model` | How well the data model serves the application — schema-to-intent mismatches, awkward code-to-DB paths. For whether the model should be rebuilt, `data-model-redesign` | no | `data-model/data-model.md` |
| `data-model-redesign` | Whether the data model should be rebuilt — reconstruct the system, compare candidate target models (incremental repair included), plan a staged migration. For a fast fit-audit of the model as it stands, `data-model` | no | `data-model-redesign/data-model-redesign.md` |
| `frontend-perf` | Frontend performance symptoms — flickering, slow loads, janky scroll, re-renders, layout shifts | yes | `frontend-perf/frontend-perf.md` |
| `repo-health` | Birds-eye view across multiple repositories — activity, staleness, CI health, open work | no | `repo-health/repo-health.md` |
| `system` | An unfamiliar whole system (or subsystem) to understand and triage at rest — comprehension maps plus cross-concern correctness/reliability/performance/data-quality risk, filed as junior-executable, tracker-deduplicated issues. `--map`: only a one-page first map of the project | no (`--map`: yes) | `system/system.md` |
| `cache` | Prompt-cache efficiency of project config (`CLAUDE.md`, `.claude/`) — section ordering, file size, auto-loaded files, tool/model stability, mid-session edits, rules-file scoping | yes | `cache/cache.md` |
| `scale` | Whether the system survives growth — high throughput, high user counts, and multi-tenancy across processes and replicas: capacity and saturation behavior, queues/workers/leases/outboxes, tenant/org/workspace/account isolation, RLS, tenant-aware rate limits and fairness, tenant-aware migrations, effects via tenant-owned credentials. A `tenant_id` column alone is NOT a trigger | yes | `scale/scale.md` |

For the selected lens, read ONLY its depth file in this skill directory and follow it exactly — never load another lens's depth (contract §1).

For every lens except `repo-health`, `data-model-redesign` and `system --map`, a step comes before the lens, one before issues are filed and one after the lens.

**Before the lens's first step,** run this command from the project's folder, as it stands. It looks for the list that the last audit of this kind kept, in the vault or in `documentation/`. Don't check first whether the script is there: a look into the plugin's folder can be refused where the command itself isn't.

```bash
python3 -B "${CLAUDE_PLUGIN_ROOT}/scripts/audit_list.py" find --lens <lens> --session "${CLAUDE_SESSION_ID}"
```

(If the command still shows an unfilled variable, run `python3 -B "<claudna-root>/scripts/audit_list.py" find --lens <lens>` instead, with `<claudna-root>` per `../_shared/claudna-root.md`, and with `--session <ID> --host <host>` where `../_shared/orchestration-guide.md` §1 gives you both.) Do what its `next` says, the first line now and the others when they are due. Where the command can't run, say so in one line. The lens then looks at everything it always looks at.

**Before issues are filed** (`--output github`), the lens's own or through `/claudna:publish`, read `last-list.md`, part "Before issues are filed", and follow it. It names the findings that aren't filed.

**After the lens's last step,** and not before, read `closing.md` and follow it: three things for this week, and the list for the next audit. Where the lens asks something at its end, such as whether to write plans, ask that alone; the last step is what follows the answer, a no included. Where it asks nothing more, neither its report nor what it mended after a pick is the audit's end: go on with `closing.md` in the same turn. With `--auto`, read it before you give the result.

Lenses that fan out dispatch research subagents. Where the host has no dispatch primitive, they scan inline and sequentially instead — one shared fallback, defined in `../_shared/orchestration-guide.md` §14 and bound for audit by `../_shared/audit-lens-contract.md`. Dispatch stays the preferred path.

## Surfaces (contract §2–§4)

- `--output artifacts` is the default for generated audit reports and plan families: retain them under the current native session's canonical artifacts directory. `--output session` is an explicit chat-only route with no file persistence. Explicit `github` and `docs` destinations export selected canonical output; the original artifacts remain. `--auto` defaults to `artifacts`; external filing occurs only when `--output github` is explicit. Follow `../_shared/audit-lens-contract.md` §2 and `../_shared/orchestration-guide.md` §1 for ownership, exact paths and unavailable-persistence behavior.

Before any delegated or local file write, resolve the actual current session owner and exact absolute `<scratch>` and `<artifacts>` paths through the shared orchestration contract. Pass the owning native SID and provider together with those paths to each delegated writer. Research and temporary inputs stay in `<scratch>`; final reports and plan families go to `<artifacts>`. Missing or unverified identity means read-only/chat-only continuation, never a guessed owner or OS-temp fallback.
- `--auto` runs non-interactively for lenses marked **Auto: yes** and emits the structured-result JSON per `../_shared/orchestration-guide.md` §10.C as the final output. For an **Auto: no** lens, emit the structured result with `"outcome": "blocked"` naming the lens as interactive-only — never improvise a non-interactive variant. `system --map` is the one such form that runs.

## Related

For production outages and live debugging, use /claudna:investigate-app — audits examine systems at rest. For reviewing an uncommitted diff or a specific PR (a change, not a system at rest), use /claudna:review-work; for hardening a plan Issue with the lens panel, use /claudna:ironclad.
