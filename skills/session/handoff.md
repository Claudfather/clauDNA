Invoked by /claudna:session in handoff mode — write the short-burst continuity tattoo at the end of a session. Counterpart to the `resume` mode.

Target: under 60 seconds with `--auto`, under 2 minutes interactive. With `--auto`: fully non-interactive — never ask the user anything; the reaper is the only pruning mechanism; silent on success.

## Steps

### 1. Read existing handoff (if any)

Read the current native session's `handoff.md` through the session-store CLI. Never edit a predecessor. If absent, this is a first-write — skip to step 3. Use only the qualified native SID/host; missing, conflicting, or unverified identity stops persistence. A manual user-requested handoff remains allowed with capture off; background capture is suppressed.

### 2. Live scan (parallel)

Run in parallel:
- `git status --porcelain`
- `git log --since="30 days ago" --oneline`
- `git stash list`
- `git branch --list`
- `gh pr list --author @me --json number,title,state,updatedAt`
- If `documentation/planning/` exists, run `grep -rE "IN PROGRESS|PENDING|✅ COMPLETE" documentation/planning/ --include="*.md"`
- If `documentation/planning/` exists, run `grep -rL "✅ COMPLETE" documentation/planning/ --include="[0-9][0-9]_*.md" --exclude="00_*"`
- If `documentation/planning/` exists, run `grep -rn "^type:" documentation/planning/ --include="[0-9][0-9]_*.md"`
- If `documentation/archive/` exists, run `grep -rnE "^(type|status):" documentation/archive/ --include="*.md"`
- If `documentation/archive/` exists, run `grep -rL "^status:" documentation/archive/ --include="*.md"`

### 3. Reaper pass

Apply the rules in `../_shared/reaper-rules.md` to the existing content. Items survive, drop, or get `(stale-flagged YYYY-MM-DD)`.

### 4. Capture this session's new items

From the session conversation, identify new:
- **Activity** — what was done (commits already covered by git log; add session-level work that didn't land in a commit)
- **Decisions** — choices made and rationale
- **Open Questions** — blockers, unknowns, pending inputs
- **Next Steps** — what the next session should start with

Then flag documentation drift from the live scan as Next Steps, per `../_shared/documentation-standard.md` §6:
- **Due for archiving:** a session under `documentation/planning/` with at least one phase (that standard's §4), every phase carrying `✅ COMPLETE`, and no `PENDING` or `IN PROGRESS` anywhere in it. A phase that was never started has no marker at all, so check every phase, not just the markers present. A session with no phases, such as a retro or a decision, is never due. A standalone plan doc is due when it carries `✅ COMPLETE` and neither of the others. → `Archive (documentation-standard §6): <sessions>`.
- **Archived but live:** a doc under `documentation/archive/` whose frontmatter `status:` is missing or not terminal for its `type:` (`../_shared/output-guide.md` §3) → `Set terminal statuses (documentation-standard §6): <docs>`.

For composed runs report pending integrated verification and the existing archive PR identity if present. Resume through /claudna:deliver and confirm the single reviewed archive through /claudna:ship after integrated verification.

One item per kind, naming every hit. Rebuild both from this scan: drop any earlier Next Steps item whose text after the timestamp starts with either lead-in, and add none when the scan is clean. Handoff only flags; it never archives or edits a doc.

Each item gets the current ISO-8601 UTC timestamp, read with `date -u +%Y-%m-%dT%H:%M:%SZ`.

**With `--auto`:** Capture silently. No user approval round.

**Without `--auto`:** Present captured items in one numbered list. Ask once: "Drop any? Pick numbers, edit, or accept all."

### 5. Regenerate State

The `State` section is regenerated from the live scan, fully overwriting any prior `State`:

```yaml
branch: <current branch>
working_tree: <clean | dirty: N modified, N untracked, N staged>
stashes: <count>
open_prs: ["#N <title> (<state>)", ...]
in_flight_branches: [<non-main feature branches>]
```

### 6. Merge

Combine reaped survivors (from step 3) + new items (from step 4). Dedupe by content (case-insensitive substring match — if a new Activity entry is a substring of an existing one, keep the existing). Preserve original timestamps on survivors. Then drop each Next Step that the merged Activity records as done, per the reaper rules: this session's work may have landed outside this directory's `git log`.

### 7. Write and publish current continuity

For an interrupted workflow with selected inputs, record its plan digest, last
accepted source and check, pending decision, and unresolved action identity per
[workflow continuity](../_shared/workflow-continuity.md). Link the selected
record and expected digest on one line under `## Workflow Evidence (session-owned)`.
Keep the selected locator unchanged while an external outcome is unknown. If the
authorized current owner updates its work record, carry the new exact locator
and expected digest forward with the unchanged unresolved action identity.

Use the v2 content format in [`templates.md`](./templates.md). Send the complete document on stdin to `session-store handoff-write --session <native-sid> --host <host> [--background] --json`. The runtime validates it and performs the atomic write. For a compatibility window, `session-store handoff-write` also writes the same bytes over `<cwd>/.claude/session.md` subject to the compatibility conditions in [`templates.md`](./templates.md), and returns that outcome as `legacy_copy` (`CLAUDNA_HANDOFF_LEGACY_COPY=0` turns the copy off); a failed copy does not change the outcome. Do not use shell temp files, `mv`, or `.gitignore` management. The copy also refuses misplaced host markers, refresh envelopes, changes to the host's final references block, and existing files over the inspection limit. Turn it off while a host writer may update the same file. After a verified write, the same command publishes the current owner's handoff reference and returns the outcome as `publish`; do not run `continuity publish` for that scope afterwards. Recorded lifecycle privacy is authoritative: a non-private captured session publishes for its bound scope, the workspace it opened in, under the `session` workflow (`published`); a private session writes only locally and skips global publication, and so does a capture-off session (`local`). The compare-and-swap replaces only the reference that scope named when this session opened, an empty slot, this session's own, or one left by a session now marked private. Otherwise, if another session has published there since, or this session has no start record and the pointer belongs to another session, the write leaves the pointer in place and returns `conflict`, with that session's ID only while that session is public: do not replace it; report it. `unavailable` carries its reason. For any other scope, and for a capture-off session once the user explicitly opts it into a scope with `continuity context --privacy public --scope <scope>`, publish with `continuity publish --session <native-sid> --host <host> --scope <scope> --kind handoff --workflow session --path handoff.md [--expect <existing-ref-hash>] --json`; compare-and-swap applies when replacing an existing reference; one left by a session now marked private needs no hash. Never set public context automatically or override private lifecycle privacy. A failed write publishes nothing.

### 8. Confirm

- **With `--auto`:** Skip this confirmation — proceed to step 9.
- **Without `--auto`:** "Handoff written to `<handoff_path returned by the runtime>`. Use `/claudna:session resume` next session." If the session produced durable, cross-session knowledge (a gotcha, a decision, a hard-won fix), add a one-line nudge: "worth persisting beyond this handoff? `/claudna:capture` distills it into the vault so the next session *recalls* it." The handoff is ephemeral session continuity; the vault is durable knowledge — different stores, so this is a genuine second step, not a duplicate.

### 9. Structured-result emission (`--auto` only)

When invoked with `--auto`, emit the §10.C structured result from `../_shared/orchestration-guide.md §10.C` as the **final** output — nothing after it. Orchestrators (and `/restart`'s pre-stop check) key off this to confirm the handoff landed instead of inferring it from file mtime.

```json
{
  "skill": "session",
  "outcome": "completed",
  "artifacts": {
    "mode": "handoff",
    "handoff_path": "<absolute path returned by the session-store writer, or null>",
    "source_sid": "<verified current native SID, or null>",
    "branch": "<current branch>",
    "items_reaped": <N>,
    "items_added": <N>
  },
  "summary": "Handoff written to <path>. <N> new items, <M> reaped.",
  "next": null,
  "errors": [],
  "blocker_description": null
}
```

Outcomes:
- `completed` — local persistence succeeded, and any public scoped publication explicitly required and authorized for this workflow succeeded. Private or unconfigured artifact-only sessions can complete with a local handoff and no global pointer.
- `partial` — write failed, identity was unavailable, an authorized/required publication failed, or a non-fatal live-scan issue occurred; set `handoff_path: null` and explain in `errors`.

Interactive mode (no `--auto`) skips this step entirely.

## Rules

- **Speed over thoroughness.** Reap, scan, write. Not a documentation exercise.
- **Reaper rules in `../_shared/`.** Do not duplicate them inline. Read `../_shared/reaper-rules.md` and apply.
- **`State` is always regenerated.** Never reaped, never merged with prior State.
- **`--auto` means silent.** Reaper is the only pruning mechanism in `--auto`; user-driven pruning is interactive-only.
