Invoked by /claudna:audit in docs mode — a rigorous audit of project documentation against the actual codebase: READMEs that drifted, setup guides that no longer work, dead links, undocumented behavior.

Update inaccuracies, mark development plan statuses, archive stale docs, and identify gaps — ensuring full handoff-readiness.

**Framing principle:** This project is being handed off to another engineering team. There must be zero gaps. Any engineer who picks up the codebase should be able to fully understand it, have complete context, and confidently edit and enhance the codebase without asking the original team a single question. See `../../_shared/planning-standard.md` for the shared quality standard that all plan output must meet.

## When NOT to use

- For code quality/tech debt → use `/claudna:audit tech-debt`
- For security vulnerabilities → use `/claudna:audit security`
- For writing new docs from scratch → just ask Claude directly

## Procedure

Follow these steps exactly in order.

### Step 1: Scope Selection

If a scope path was provided as the focus argument (e.g., `docs/`, `documentation/`), use it and skip asking.

**If it names files** (e.g., `README.md`), of whatever category, an architecture document or a development plan too: follow `claims.md` in this lens directory for each of them, then go to Step 6. It shows a list of the document's claims first and changes nothing before the person picks. A folder or a global review takes Steps 2 to 6. With `--auto`, Autonomous Mode says which of them get the list.

Otherwise ask the user:

1. **"Review a specific folder?"** → user provides a path (e.g., `./documentation`, `./docs`)
2. **"Global review?"** → scan the entire project for documentation files

If the user chooses a global review, search for:
- All `*.md` files in the repo
- Common doc directories: `docs/`, `documentation/`, `doc/`

Automatically detect and exclude archive/legacy folders from the active review set:
- `archive/`, `legacy/`, `.archive/`, `old/`, `deprecated/`
- Note their existence to the user but do not include them in the active audit

### Step 2: Discovery & Inventory

Find all documentation files within scope. Categorize each doc:

| Category | Description |
|----------|-------------|
| **Coding overview** | Describes architecture, systems, code structure, APIs |
| **Development plan** | Describes phases of work, roadmaps, feature plans |
| **Guide/runbook** | How-to, setup, operational procedures |
| **Reference** | API docs, config references, schemas, changelogs |
| **Other** | Anything that doesn't fit above |

Present the inventory as a table:

```
Documentation Inventory
═══════════════════════════════════════════════════════
  File                        Category           Modified
  docs/architecture.md        Coding overview    2025-01-15
  docs/roadmap.md             Development plan   2025-02-01
  README.md                   Guide/runbook      2025-02-10
  CHANGELOG.md                Reference          2025-02-10
═══════════════════════════════════════════════════════
  4 files found (1 overview, 1 plan, 1 guide, 1 reference)
```

A README is always a **Guide/runbook**, whatever it describes. Below the table, say how many of them are READMEs and guides, and ask in the same question which of these to check: each one gets a list and a question of its own (Step 4.5). If the answer doesn't say, check only the README at the top of the scope, and name in the report how many were not checked.

Ask the user to confirm the inventory and categories before proceeding. The user may exclude files or recategorize.

### Step 3: Coding Overview Audit

For each document categorized as **Coding overview**:

1. Read the document thoroughly
2. Use subagents (Task tool with `Explore` type) to trace every claim back to real code — or, where the host has no dispatch primitive, trace the claims inline and sequentially per `../../_shared/orchestration-guide.md` §14.2:
   - File path references → verify files exist at stated paths
   - Function/class mentions → verify they exist and match descriptions
   - Architecture claims → verify the described patterns in the actual code
   - Integration descriptions → verify connections between systems
   - Config references → verify config files and their current values
3. **Update statements to be true** — fix inaccuracies, wrong file paths, renamed functions, changed APIs
4. **Remove things no longer valid** — deleted features, removed integrations, dead code references
5. **Add detail where missing** — new modules not yet documented, undocumented config, implicit patterns. Think: "What would confuse a senior engineer on day 1?"
6. After edits, show a summary of what changed and why

**Important:** Only modify documentation files. Never touch code files.

### Step 4: Development Plan Audit

For each document categorized as **Development plan**:

1. Read the plan and its phases/sections
2. Use subagents to cross-reference each item against the codebase
3. Mark each section/phase with a status marker from `../../_shared/documentation-standard.md` §5:

| Marker | Meaning |
|--------|---------|
| `✅ COMPLETE` | Code exists, feature is implemented |
| `IN PROGRESS` | Partial implementation exists |
| `PENDING` | No implementation found |

4. Update the doc in place with status markers, in the body. If the doc has frontmatter, roll its `status:` up per the same §5; a marker never goes in frontmatter
5. If the **entire document** is fully completed or no longer valid (superseded, abandoned):
   - Ask the user for confirmation
   - Archive it per `../../_shared/documentation-standard.md` §6: `git mv` so the rename is tracked in history, then the terminal `status:` §6 picks. A doc under `documentation/planning/` follows §6 entirely, destination and any missing frontmatter included. For any other doc, ask the user for the location (default `archive/` in the doc's parent directory), and set a status only if it already has frontmatter
   - Create the archive directory first with `mkdir -p` if it doesn't exist
   - Note the move in the summary

### Step 4.5: READMEs and Guides

For each document categorized as **Guide/runbook** that the user chose in Step 2, one after the other, follow `claims.md`: a list of its claims comes first, and only what the user picks is mended.

### Step 5: Gap Analysis

After reviewing all docs, identify:

- **Undocumented systems** — code modules, services, or significant logic with no corresponding documentation
- **Missing setup/onboarding steps** — things a new engineer would need to know to get started
- **Stale cross-references** — docs linking to other docs that have moved, been archived, or deleted
- **Missing context** — decisions, trade-offs, or "why" explanations that aren't captured anywhere

Present findings as a list and ask the user which gaps to address:
- Create new documentation
- Extend existing documentation
- Skip (note for later)

Execute the user's choices — create or update docs as requested.

### Step 5.5: Adversarial Review Pass on Gap Proposals

Follow `../../_shared/pre-handoff-checklist.md` for the general procedure. The adversarial-review `--dispatch` output is markdown with YAML frontmatter per `../../_shared/contracts/lens-result-contract.md` — parse `status` from frontmatter and findings from body sections. For the docs lens, the workflow is adapted:

1. Write each gap-fix proposal to `<scratch>/proposals/<gap-slug>.md`, using the exact current-session scratch path from `../../_shared/orchestration-guide.md` §1. Resolve the native SID/provider and exact paths before dispatch; never create an OS-temp or guessed replacement.

2. Run the pre-handoff checklist against each scratch file.

3. Fold findings into the proposed content before applying. Specifically: if a finding's `concern_area` is `compatibility` (e.g., "this onboarding step assumes Python 3.10 but project uses 3.8"), revise the content to match observed code reality.

4. Present the revised proposals to the user (interactive mode) or apply directly (`--auto` mode). In `--auto` mode, apply none to a README or guide: name them in the report.

In `--auto` mode, adversarial findings are folded silently. The summary report (Step 6) MUST mention how many adversarial findings were addressed, in the `summary` field of the `--auto` structured result (§10.C).

### Step 6: Summary Report

Print a final report:

```
Documentation Review Complete
═══════════════════════════════════════════════════════
Files reviewed:    N total
  Coding overview: N (N updated)
  Development plan: N (N updated, N archived)
  Guide/runbook:   N (N updated)
  Reference:       N
  Other:           N

Changes made:
  - docs/architecture.md: Fixed 3 file paths, added new API section
  - docs/roadmap.md: Marked Phase 1 ✅ COMPLETE, Phase 2 IN PROGRESS, Phase 3 PENDING
  - docs/old-plan.md: Archived → archive/old-plan.md (fully completed)

Gaps identified:
  - No documentation for the auth middleware module
  - Missing onboarding guide for local development setup
  - 2 broken cross-references fixed

Handoff readiness: [assessment]
Could a new engineer onboard from these docs alone?
═══════════════════════════════════════════════════════
```

## Notes

- Uses subagents heavily for codebase exploration — keeps main context clean while doing deep code tracing.
- Always asks before archiving or creating new files.
- Every edit decision is filtered through: "Would a new engineer understand this?"
- Does NOT touch code files — only documentation.
- Archive folder detection is flexible — looks for existing `archive/`, `legacy/`, `.archive/`, or asks the user.
- If the project has no documentation at all, suggest a minimal doc set: README, architecture overview, and development plan.

---

## Output Targets

This lens defaults to `--output artifacts` for its final review report and supports explicit `session`, `github`, and `docs` destinations. Its distinctive documentation fixes remain in the selected project files. `session` is chat-only and creates no report file.

Follow the output guide at `../../_shared/output-guide.md`:
- For `github`: write each finding as a doc (frontmatter + the Section 4 body skeleton) and delegate to `/claudna:publish <file> --to github-issue --repo <repo>` — publish validates, dedups, and applies labels from `tags:`. Apply `docs` label. Auto-fix verifiable inaccuracies first, then create issues for gaps requiring human judgment; a document that follows `claims.md` is mended only by the user's pick.
- For `artifacts` (default): retain the sanitized final review report with `/claudna:publish <artifacts>/00_DOCS_AUDIT.md --to artifacts`; preserve intentional user-approved source documentation edits.
- For `session`: present the review in chat only; do not write a report file.
- For `docs`: explicitly export a selected canonical report with `/claudna:publish <artifacts>/00_DOCS_AUDIT.md --to docs --dir <user-selected-directory>`; this does not replace the source documentation edits.

After creating issues, present the batch summary and return issue URLs for audit tracking.

---

## Autonomous Mode (--auto)

When `--auto` is set (see orchestration guide Section 10), run fully non-interactively and default to retaining the final report under `<artifacts>`. Create GitHub Issues only when `--output github` is explicit:
1. Use the scope path from the focus argument or default to global review
2. Skip user confirmation of inventory (Step 2) — proceed with auto-categorization
3. Auto-fix verifiable inaccuracies in coding overviews (wrong file paths, renamed functions) — commit fixes directly
4. Auto-mark development plan statuses
5. Auto-archive fully completed plans
6. For READMEs and guides, named or in the folder, follow `claims.md` up to the list, the list only, in the report: ask nothing, mend nothing and commit nothing of it. Per file, the report says how many sentences are no longer true and that none of them was mended. Architecture documents and plans keep items 3 to 5, named or not.
7. With explicit `--output github`, create GitHub Issues for gaps that require human judgment (new docs to write, structural decisions)
8. **Emit the structured-result shape** per `../../_shared/orchestration-guide.md` §10.C as the FINAL output of the run — a fenced ```json block with no text after:

```json
{
  "skill": "audit",
  "outcome": "completed",
  "artifacts": {
    "lens": "docs",
    "issues_created": ["https://github.com/org/repo/issues/789", "..."],
    "files_changed": 3,
    "lines_added": 12,
    "lines_removed": 5,
    "branch": "<branch if commits were pushed, or null>",
    "auto_fixes_committed": ["docs/architecture.md", "docs/services.md"],
    "gaps_filed_as_issues": 2,
    "plans_archived": 1
  },
  "summary": "<2-3 line digest of fixes and gaps>",
  "next": null,
  "errors": [],
  "blocker_description": null
}
```

- Inline auto-fixes are reflected in `files_changed`, `lines_added`, `lines_removed`, `auto_fixes_committed`.
- Gaps that needed human judgment are reflected in `issues_created` and `gaps_filed_as_issues`.
- `outcome` is `completed` on full success; `partial` if some auto-fixes were attempted but failed (record in `errors`).
