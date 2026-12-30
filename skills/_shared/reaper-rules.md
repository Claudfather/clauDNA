# Reaper Rules — the `/claudna:session` engine

The reaper runs in memory on handoff preparation and resume reads (`/claudna:session`; checkpoint deliberately never reaps). It prunes the selected predecessor's content for briefing or uses the current session's existing content when preparing a write. A predecessor is immutable: resume never writes reaped content back to that predecessor. New writes belong only to the verified current native session at `R/sessions/<native-sid>/handoff.md`.

## Inputs

- The selected handoff content returned by scoped continuity resolution, or the current native session's own `handoff.md`
- A live scan of the current cwd:
  - `git status`, `git log --since="30 days ago"`, `git stash list`, `git branch --list`
  - `gh pr list --author @me --json number,title,state,updatedAt`
  - File-presence checks for any path mentioned in handoff items
  - Status markers (`IN PROGRESS`, `PENDING`, `✅ COMPLETE`) in current-owner artifact plans or explicitly selected scoped/legacy plan paths, validated per source-guide §3; no broad session scan or latest-session selection
- The current ISO-8601 UTC timestamp
- The date of the handoff that is read: the `aged_from:` line of its header, else its `last_updated:`

## Per-section rules

| Section | Rule | Action |
|---|---|---|
| `State` | Never reaped — always overwritten from live scan | n/a |
| `Workflow Evidence (session-owned)` | One active record outside the four reaped lists | Preserve the selected locator while the action outcome is unknown |
| `Activity` | Item timestamp > 7d before the date of the handoff that is read, on `resume` only | hard drop |
| `Activity` | Item references a PR/branch that no longer exists and does not say that its work is finished or merged. One that says so stays, since that is how a branch ends; the cap of 10 and the age at the next resume still apply to it | hard drop |
| `Open Questions` | Item timestamp > 14d old | never drop by age |
| `Open Questions` | The question is answered, by the handoff itself or by the live scan | drop |
| `Open Questions` | The question's own subject, the one thing it asks about, is a PR that is now closed or merged, or a plan phase that is now complete. A PR or phase named as context, as an example or as a place to send the answer is not the subject. In doubt, keep it | drop |
| `Decisions` | Item timestamp > 30d before the date of the handoff that is read, on `resume` only | soft — see "LLM judgment" below; default to drop if no current signal |
| `Decisions` | Referenced verbatim by a current Next Step | never auto-drop (overrides the TTL soft rule) |
| `Next Steps` | Commit message since last handoff references the step as done | hard drop, move to Activity with the commit timestamp |
| `Next Steps` | An `Activity` item with the same or a later time, or the current conversation, says that the step is done. On a handoff, the Activity this session adds counts too | hard drop. Keep the step while any part of it is open, reworded to that part. When only the conversation says so, add an Activity item for it |
| `Next Steps` | Plan phase referenced is now `✅ COMPLETE`, unless the item is a documentation flag that handoff step 4 rebuilds (its text after the timestamp starts with `Archive (documentation-standard §6):` or `Set terminal statuses (documentation-standard §6):`) | hard drop |
| `Next Steps` | Pure timestamp | never drop by TTL alone |
| Any of `Activity` / `Decisions` / `Open Questions` / `Next Steps` | Section exceeds 10 bullets after other rules apply | drop oldest-first until ≤ 10 bullets remain (capacity cap, regardless of TTL) |

**The two age rows count from the handoff that is read, not from today, and only `resume` applies them.** A handoff that is being written drops nothing by age; the next resume does, counting from that handoff. So the first resume after a break still has what the last days before the break recorded.

## "Soft" rules — LLM judgment criteria

**Definition:** "current Next Step" means any bullet in the file's `## Next Steps` section that has not itself been dropped by this reaper pass.

When a soft rule fires, evaluate the item against current state. Drop if **all** are true:

1. No recent commit, PR, or plan-doc activity references the item's content
2. No current Next Step depends on the item
3. The item's content is not flagged with explicit "keep" intent (e.g., "[pin]" suffix)

Otherwise: keep with a `(stale-flagged YYYY-MM-DD)` suffix appended once. If the suffix is already present and conditions still match for drop, drop on the next pass.

## Output

The reaper returns a new in-memory representation with stale items removed and survivors preserved. Handoff may persist a new document only to the current session through the atomic session-store writer. Resume does not write back to the predecessor. Checkpoint does not invoke the reaper.

## Determinism

Hard drops are mechanical. The two `Open Questions` drops need the question read, not matched for a PR number. Soft drops involve LLM judgment, but the criteria above must be applied consistently — do not improvise. Treat the criteria as a checklist.
