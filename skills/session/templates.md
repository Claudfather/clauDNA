# Handoff content format — native session-owned continuity

Schema version: 2. The durable file belongs to the verified native session at `R/sessions/<native-sid>/handoff.md`. `handoff-write` accepts complete content on stdin; the runtime validates the v2 schema, absolute cwd, UTC timestamp, and 1 MiB bound, then persists atomically. The current artifact path is separate from source-session identity. This is the source contract; native-host and downstream consumer acceptance remain pending.

```markdown
---
cwd: <absolute path to the session working directory>
last_updated: <ISO-8601 UTC, e.g. 2026-11-11T14:30:00Z>
schema_version: 2
---

## State
branch: <current branch>
working_tree: <clean | dirty: N modified, N untracked, N staged>
stashes: <count>
open_prs:
  - "#N <title> (<state>)"
in_flight_branches:
  - <branch-name>

## Activity
- <ISO-8601 UTC> — <one-line summary, prefix with short hash if from a commit>

## Decisions
- <ISO-8601 UTC> — <decision and rationale>

## Open Questions
- <ISO-8601 UTC> — <blocker, unknown, pending input>

## Next Steps
- <ISO-8601 UTC> — <what the next session should start with>
```

`handoff-auto.md` repeats this format so that an unattended handoff needs one file. Change both together.

## Format rules

- A copy that `resume` writes has one more header line, `aged_from: <ISO-8601 UTC>`: the date of the handoff it was made from, while `last_updated:` stays the time of writing. The next resume counts ages, and what changed since, from it. A handoff leaves the line out; a checkpoint keeps it. A header without it is dated by `last_updated:`.
- Every bullet under Activity / Decisions / Open Questions / Next Steps starts with an ISO-8601 UTC timestamp followed by ` — ` (em-dash with spaces). The reaper parses on this format.
- `State` is regenerated on handoff/resume writes — never merged with prior content. Checkpoint refreshes `branch`/`working_tree` only and preserves the remaining State fields.
- Empty sections may be omitted.
- A block between `<!-- <name> begin -->` and `<!-- <name> end -->` lines belongs to the host. Do not compose, copy or edit one: `handoff-write` keeps those of the file it replaces, byte for byte, at the end.
- An interrupted run may add one `## Workflow Evidence (session-owned)` section
  immediately after the frontmatter, with one line (at most 4 KiB) carrying the selected record locator and expected
  SHA-256. Ordinary section limits and reaper rules do not apply. Preserve it
  while the selected action is unresolved, following
  [workflow continuity](../_shared/workflow-continuity.md).
- A bullet may carry a `(stale-flagged YYYY-MM-DD)` suffix added by the reaper. On the next pass, if the soft-drop conditions still hold, the bullet is dropped.
- A bullet may carry a `[pin]` suffix added by the user to opt out of soft drops.
- Maximum 10 bullets per section. If a section grows past 10, the reaper drops oldest-first regardless of TTL.

## Migration from schema_version: 1

Legacy project and personal files may use schema_version: 1 (no per-item timestamps; plain bullets; frontmatter with `session_date`). Import only an explicitly selected project file, or the exact authorized slug-based personal path. Preserve the source unchanged. Bind selected source bytes with their SHA-256 and verify the hash before mutation. Assign `session_date` as the timestamp for every imported item in the v2 copy, and as its `aged_from:`, then reap that copy in memory. An immutable receipt records the source fingerprint and makes repeated imports idempotent across targets; changed content requires explicit `reimport`. A missing/corrupt receipt or stale pointer stops resolution without fallback.

## Stable surface

The source contract declares only these guarantees; broader compatibility remains unaccepted by downstream readers:

- On successful handoff/checkpoint persistence, the runtime returns an absolute `handoff_path` owned by the verified native session SID, with durable filename `handoff.md`. This path is not the source SID for a resumed predecessor.
- `last_updated:` is an ISO-8601 UTC timestamp.
- Persistence is atomic. If identity or storage is unavailable, the structured result uses `handoff_path: null`; a guessed location is not evidence of a write.
- **Compatibility window:** after a successful write, `session-store handoff-write` also writes the same handoff over `<cwd>/.claude/session.md`, atomically, when that is an existing regular file in a real `<cwd>/.claude/` directory. It never creates the file or the directory, never follows a symlink at either, and skips the copy when the handoff contains
the session-owned workflow evidence marker. The header's cwd must resolve to the session's recorded working directory or another directory in the same verified Git worktree. This also applies to private sessions. Without a verified origin, including when capture is off and no origin was recorded, the copy is skipped.
It returns the outcome as `legacy_copy` with `written`, `skipped` (with its reason), `failed` or `off`. A failed copy never fails the session-owned write. `CLAUDNA_HANDOFF_LEGACY_COPY=0` turns it off. The copy serves readers that still read the per-cwd file 0.34.x wrote (Claudfather/Claudlobby#2924). A later release removes it, with notice under a breaking heading.

Section names, ordering, `schema_version`, and other fields are informal and may change without notice. Changing a declared guarantee is a breaking change and requires a `CHANGELOG.md` entry under a breaking heading. These source-level promises do not establish native host or external consumer acceptance.


Complete content is submitted through `session-store handoff-write`; do not use shell temp files or `mv`. After a successful write, handoff publishes its scoped reference in the same command, only when effective privacy permits discovery. Checkpoint passes `--no-publish`: it writes the current owner and retains any existing pointer without advancing a predecessor.
