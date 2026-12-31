Invoked by /claudna:session for `handoff --auto`: save this session's handoff before a host stops the session. The host waits a short time only, and a handoff that is not written by then is lost. So write first, from what you already know.

This file is complete. Do not read `handoff.md`, `templates.md` or anything under `../_shared/` for it, except where step 3 names one. Ask nothing, and say nothing between the steps.

`session-store` is `python3 -B "<loaded-package>/lib/claudna/session_store"`. Use the verified native session ID and host (SKILL.md, Identity). Without them, write nothing and go to step 4 with `partial`.

## Steps

### 1. Look, once

In one message, as separate parallel calls:
- `git status --porcelain`
- `git branch --show-current`
- `git stash list`
- `date -u +%Y-%m-%dT%H:%M:%SZ`
- `session-store paths --session <native-sid> --host <host> --kind handoff`
- `session-store scratch --session <native-sid> --host <host> --label handoff`, which prints a new folder of this session

A call that fails, such as `git` outside a repository, leaves its field out. Do not repeat it.

### 2. Read this session's own handoff

Read the path that `paths` printed. If there is no such file, this is the first save. Read no other session's file.

### 3. Write

Compose the whole document from the conversation and the file you just read. In one message, first write it with the Write tool to `<scratch>/handoff.md`, in the folder that `scratch` printed, then save it:

```sh
session-store handoff-write --session <native-sid> --host <host> --json < <scratch>/handoff.md
```

The document:

```markdown
---
cwd: <absolute path to the session working directory>
last_updated: <the time from step 1>
schema_version: 2
---

## State
branch: <current branch>
working_tree: <clean | dirty: N modified, N untracked, N staged>
stashes: <count>

## Activity
- <ISO-8601 UTC> — <what was done>

## Decisions
- <ISO-8601 UTC> — <decision and why>

## Open Questions
- <ISO-8601 UTC> — <what nobody has answered yet>

## Next Steps
- <ISO-8601 UTC> — <what is still to do>
```

- **Open work comes first.** Every step still to do and every unanswered question goes in, with the file, branch or number that the next session needs. Keep Activity and Decisions to what it cannot see in Git.
- New bullets get the time from step 1 and go after the older ones. One line each, at most 10 in a section. Past that, drop the oldest Activity and Decisions, but join open questions or steps that belong together: open work is never dropped for room. Leave out an empty section.
- What a handoff read with `--from` says is not captured as your own.
- Keep the file's bullets as they are, with their times. Drop one only when this conversation shows that the step is done or the question is answered. The next `resume` does the full clean-up.
- `State` is written new each time. Do not look up pull requests, branches or plans for it.
- Leave out an `aged_from:` line: a handoff is dated by its own `last_updated`.
- Keep a `## Workflow Evidence (session-owned)` section unchanged, directly after the header. Only when this session has an interrupted workflow whose record is not in the file yet, add it as [workflow continuity](../_shared/workflow-continuity.md) says.

This is a requested handoff, so it is saved with session capture off too: do not add `--background`.

If the command refuses the document, correct what it names in that file and save once more. Never write the handoff itself with another tool, and never run `continuity publish` after it.

### 4. Report

The structured result is the final output, with nothing after it:

```json
{
  "skill": "session",
  "outcome": "completed",
  "artifacts": {
    "mode": "handoff",
    "handoff_path": "<handoff_path that the command returned, or null>",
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

- `completed`: the handoff is written. A `legacy_copy` that was not `written`, or a `publish` that is `conflict` or `unavailable`, goes in `errors` and does not change the outcome. So does `--copy`: `No copy for another person: it needs a person's yes.`
- `partial`: no identity or no write. `handoff_path` is null, and `errors` says why.
