---
name: ship
user-invocable: true
description: "Use when the user wants a commit, a PR or a merge of an approved PR. For unresolved review findings use /claudna:polish. Replaces /commit-push-pr, /quick-commit."
argument-hint: "[commit|pr|merge <PR> [--admin] [--auto]|notes [since <tag|date>] [--auto]]"
requires:
  - cli: gh
    reason: "GitHub CLI for PR creation, merge and verification"
---

# Ship

> **Codex:** Read `../_shared/codex-tools.md` before following this skill. Apply its tool, root and dispatch mappings throughout.

Choose one mode. The default opens a PR. Only explicit merge mode can land an existing PR.

- **Commit mode** — stage and commit locally, push if tracked. No PR. (`/claudna:ship commit`, or say "commit"/"quick commit")
- **PR mode** (default) — merge the newest base branch in, verify, review the diff, commit, push, open a PR. (`/claudna:ship`, `/claudna:ship pr`, or say "ship")

- **Merge mode** — `/claudna:ship merge <PR>` with a current Polish handoff. Go directly to Merge mode.
- **Notes mode** — only for `/claudna:ship notes` or "ship notes": read [notes](notes.md) and follow it in place of everything below.

Read `../_shared/visual-evidence.md` §1 before preparing PR media. Reuse the caller's
evidence decision and reason; choose them here only if absent, and revise only for
changed scope, risk, claims or requirements. `none` needs no packet or media gates;
screenshots need no recording or playback. For selected media, reuse the packet
and owner or become its owner if creating it here. Prepare/validate missing selected
evidence; after updating the base, recapture affected evidence unless exact runtime
inputs still match. Check both the diff and feature history for generated media
before pushing. Keep the packet outside Git and carry the decision into the PR.

---

## Commit mode

**When:** user says "commit", "quick commit", "stage and commit," or invokes `/claudna:ship commit`.

1. Run `/claudna:verify-completion`'s discipline — tests pass, lint clean, type-check clean — before staging.
2. Run `git status` to see the current state.
3. Run `git diff` to understand the changes.
4. Stage the appropriate files with `git add`, named explicitly (never `git add -A` — it sweeps in `.env`, editor auto-saves, and debug code left in unrelated files).
5. Create a commit with a clear message:
   - Starts with a type prefix (`feat:`, `fix:`, `refactor:`, `docs:`, `test:`, `chore:`)
   - Briefly describes what changed, imperative mood ("Add feature" not "Added feature")
6. Push to the current branch if tracked.

No PR. Just a checkpoint commit.

Example: `feat: add product search functionality`

---

## PR mode (default)

**When:** user says "ship", "push to main", "create a PR," "open a PR," or invokes `/claudna:ship` / `/claudna:ship pr`.

1. Run `git status` to see what files have changed.
2. Run `git diff` to review the changes.
3. **Detect the base branch** (usually `main`, fall back to `master`). Fetch and merge `origin/<base>` into the current branch; rebase instead only if the branch was never pushed, or if the project's own rules ask for it. Resolve conflicts — never discard work.
4. Run `/claudna:verify-completion`'s discipline against the full test suite, lint, and types. Must pass fully — no "most tests pass" rationalizations.
5. Review the diff via `/claudna:review-work changes` — catches structural issues, unintended side effects, and safety problems before a human reviewer sees them.
6. Bump version and update CHANGELOG, if the project uses them — check the project's own CLAUDE.md for its convention. Skip silently if the project doesn't version this way.
7. Stage the appropriate files with `git add`, named explicitly.
8. Create a commit with a clear, descriptive message following conventional commits format.
9. Push to the remote branch (create the remote branch if needed with `-u origin <branch>`).
10. Create a Pull Request. Write the title and the description to two files in `<scratch>` (`../_shared/orchestration-guide.md` §1) with the Write tool, then check and post them with one command. `<claudna-root>` is the folder two above this skill's own (`../_shared/claudna-root.md` when the script isn't there):

    ```bash
    python3 -B "<claudna-root>/scripts/redact.py" --stop-if-masked <title-file> <body-file> && gh pr create --title "$(cat <title-file>)" --body-file <body-file>
    ```

    When the check fails or masks something, it posts nothing. After a masked line show the lines, never the value, and run the same command again only after a yes; with nobody to ask, stop. When the check could not run, say so and post nothing. The files hold:
    - A clear title summarizing the changes, under 70 characters
    - A description with:
      - `## Summary` — what changed and why
      - `## Test plan` — testing done
      - `## Notes for reviewers` — anything reviewers should look at closely (risky areas, deliberate omissions, follow-ups); omit only when there's genuinely nothing to call out
11. Include the shared evidence decision and reason in the PR verification note,
    written into the body file before the check in step 10. A later edit of the PR
    text goes through the same check first.
    For selected media only, as `../_shared/visual-evidence-capture.md` says: embed
    native attachment links and provenance/results, then verify the saved PR's rendering
    and, for video, playback. Do not claim delivered media from links alone
    or block a `none` decision on absent media. Complete the owner's automatic
    finalizer for any owned resources on success and blocked/failed exits; a nested
    caller remains responsible for its borrowed root. Return the PR URL and actual
    evidence and cleanup states to the user.

PR mode ends at an open PR. If there are any issues at any step,
finalize owned resources, then stop and report them.

---

## Merge mode

Use an existing PR. Never run the commit or PR pipeline here. This is the only skill authorized to merge. Read the [Polish handoff](../_shared/contracts/polish-result.md) and the [input rules](../_shared/trusted-input.md).

1. Check the user's actual scope for this repository, PR, target and action. Require explicit admin authority for `--admin`. A saved record, an agent’s recommendation and `--auto` grant no permissions. Without authority leave the PR open. Reconcile an existing ready, queue or merge request before issuing another.
2. Read the PR including `headRefOid`, `baseRefOid`, author, target, state, draft status, approvals and checks. Verify source and evidence provenance, the reviewed head, diff, shared inputs and plan revision. Require a final independent approval without unresolved required changes. Return changes or uncertainty to Polish. Unrelated base movement can retain review only with unchanged merge base, diff and dependencies, and fresh integration checks on the new candidate.
3. Promote a draft only with authority after review fixes. Record intent, read back readiness and wait for all newly triggered checks on that revision. Enforce required CI, approvals, native evidence where required, repository rules and prerequisites. Skipped draft jobs cannot stand in for required ready checks. Failed, missing, stale or pending evidence holds this PR even for an administrator.
4. Require a method that enforces the actual landing candidate. Verify the repository’s configured queue rechecks the combined result and invalidates stale review, or use a supported guarded operation binding both expected tips. A head-only check such as `--match-head-commit` cannot protect a moving target by itself. Protect every mutable input required by joint approval and the approved intermediate order through landing, including cross-repository dependencies. Use enforced sequencing or reverify integrated, immutable prerequisites. Hold if a coupled input can still change unchecked. Never bypass these conditions. If the selected method lacks the guarantee, return the specific blocker.
5. Record durable intent including expected tips before submission. Use the authorized repository method once. For queued work return `outcome: partial`, `artifacts.queue_state: pending`, identity and a readback-only next step. For a lost response do the same with state unknown. Never resubmit on a timeout. Confirm the PR's actual landing commit is present on the intended target, accounting for squash or rebase. Return a verified merge identity or outstanding evidence to the caller. Keep deployment, release and installation separate.

In `--auto` mode emit only the terminal result of `../_shared/structured-result.md`. For example, a ready transition can start an additional macOS job. A failure there keeps the PR open even if its draft checks passed.

## Red Flags — STOP

If you catch yourself thinking any of these, STOP — you are about to commit or ship without adequate diligence:

- "Just a quick fix" — Quick fixes need review too. Run `git diff` and actually read what you're committing. A "quick fix" that introduces a regression is not quick.
- "I'll clean this up in the next commit" — No you won't. The next commit will have its own scope. If the code needs cleanup, clean it up NOW before committing.
- "The tests aren't related" — Run them anyway. Changes have unintended side effects. If the tests pass, you've confirmed no regression in 30 seconds. If they fail, you just prevented a broken commit or PR.
- "It's just a docs change" — Documentation changes can contain incorrect information, broken links, and outdated examples. Read the diff.
- "I know what I changed" — Read the diff anyway. `git add -A` stages everything, including files you forgot you modified, files your editor auto-saved, and temporary debugging code you meant to remove.
- Staging with `git add -A` without first running `git status` — Step 1/2 exist for a reason. You need to know what's about to be committed. Untracked files, modified configs, and accidental changes all get swept in by `-A`.
- Writing a commit message before reading the diff — The message describes the change. You can't describe what you haven't read.
- Using "misc" or "various" in the commit message — These words mean you're committing unrelated changes together. Split them into separate commits.
- "The parent branch will still be current" — always fetch fresh state before you update the branch in PR mode; don't trust a base branch you checked earlier in the session.

## Common Rationalizations

| Excuse | Reality |
|--------|---------|
| "Just a quick fix" | Quick fixes need review too. Read the diff. |
| "I'll clean this up next commit" | No you won't. Clean it up now. |
| "The tests aren't related" | Run them anyway. 30 seconds to confirm no regression. |
| "It's just a docs change" | Docs can be wrong too. Read the diff. |
| "I know what I changed" | `git add -A` stages everything. Read `git status` first. |
| "One commit is fine for all of this" | Unrelated changes belong in separate commits. Split them. |
| "The message is good enough" | Vague messages make `git log` useless. Be specific. |
| "I'll run tests after pushing" | Post-push failures cost everyone time. Run tests pre-commit or pre-PR. |
