# Plan status and archive

Sections 5 and 6 of the [documentation standard](documentation-standard.md); §4 and §8 are there.

**What a plan needs.** Its frontmatter has `title:`, `type: plan`, `status:`, `owner:` and `created:` (`YYYY-MM-DD`). Its `status:` is `draft` or `active`, and at the end `completed`, `superseded` or `archived`. That is all a plan needs from `../_shared/output-guide.md` §3; open it only for another type.

## 5. Status Markers

Embed these in the body of plan documents: a doc's status line, the overview's phase rows, each deliverable. They are machine-read by `/claudna:session` (resume and handoff modes) and `/claudna:build`:

| Marker | Meaning |
|--------|---------|
| `PENDING` | Not started |
| `IN PROGRESS` | Started, not finished — including work that has partly shipped |
| `✅ COMPLETE` | Done, PR merged |

**Markers and frontmatter `status:`.** Markers record the progress of the work inside a doc. Frontmatter `status:` records the doc's lifecycle in its type's vocabulary, which Claudron's [`SCHEMA.md` §Status vocabulary](https://github.com/Claudfather/Claudron/blob/main/SCHEMA.md#status-vocabulary-per-type) owns; `../_shared/output-guide.md` §3 is clauDNA's rendered copy, terminal values included. Neither can be computed from the other, so frontmatter rolls the markers up: the skill that writes a marker updates `status:` in the same edit, at three points.

1. **Work starts** (the first `IN PROGRESS`): a `draft` plan becomes `active`. A type without `active` keeps its status until the work is done.
2. **Work is done** (every marker in the doc `✅ COMPLETE`, final PR merged): `completed`, if its type has it.
3. **The doc is archived:** a terminal status, picked by §6.

Every change to `status:` also sets `updated:` to the date. Three more rules:

- **A marker never goes in frontmatter.** `status: ✅ COMPLETE` isn't a valid value.
- **`PENDING` fits `draft` or `active`.** Approval isn't a marker: an approved plan can still be waiting to start.
- **Partly shipped work is `IN PROGRESS`**, however long the rest waits — never `PENDING`.

## 6. Archive Convention

Archive a session when it has at least one phase (§4) and every phase is `✅ COMPLETE`, a standalone plan doc when it carries `✅ COMPLETE` and no other marker (§5), and either one when it was abandoned or replaced. Every skill that archives follows these steps:

1. Move it with `git mv`, so its history follows. `git mv` doesn't create `documentation/archive/`, so make it first if it's missing:

   ```
   mkdir -p documentation/archive
   git mv documentation/planning/<category>/<session>/ documentation/archive/<session>/
   # or, for a standalone plan doc:
   git mv documentation/planning/<category>/<doc>.md documentation/archive/<doc>.md
   ```

2. Give every doc a terminal frontmatter `status:` from its type's terminal values (`../_shared/output-guide.md` §3). A doc with no frontmatter first gets the fields `../_shared/output-guide.md` §3 requires; a plan's `type:` is `plan`. Then take the first rule that fits:
   1. A doc that is already terminal keeps its status, such as a `ratified` decision or a `completed` review.
   2. `superseded` if another doc replaced it and its type has `superseded`; otherwise go on to rule 3. Either way, set `superseded_by:` to the replacement as a quoted wikilink, `"[[<its title>]]"`. Claudron's `SCHEMA.md` makes the field a wikilink, and YAML reads a bare `[[…]]` as a list.
   3. `completed` if its work shipped and its type has `completed`.
   4. `archived` otherwise: abandoned work, or a type with no `completed`.

   Where the status changes, set `updated:` to the date too (§5).
3. Update cross-references to the old path.

Commit all three steps together, so no commit leaves a broken link or a live status. Nothing under `documentation/archive/` keeps a live status, because the directory doesn't say a doc is done; its `status:` does.

That commit reaches the default branch through a pull request, never a direct push, since the default branch may be protected:

- **Standalone finished work rides its final PR.** Commit the archive on the branch of the PR that completes the session's last phase, or that completes a standalone plan doc, so the work and its archive land together when that PR merges.
- **Anything else gets its own branch and PR:** an abandoned or replaced session, or a finished one whose final PR merged without the archive.

**Composed runs** wait for integrated verification of the full plan. Deliver tracks one separate reviewed archive PR with the move, status and links together. Resume that PR by identity and confirm its landing through /claudna:ship. Frozen inputs remain unchanged. Canonical artifacts stay terminal in place.

For standalone work `/claudna:build` archives in Step 7, on its final PR's branch, and `/claudna:audit repo-health` archives abandoned sessions. `/claudna:session` handoff mode flags sessions and standalone plan docs due for archiving and archived docs whose `status:` is still live (§8).
