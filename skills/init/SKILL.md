---
name: init
user-invocable: true
disable-model-invocation: true
description: "Use when initializing project instructions or managing personal developer preferences across Claude Code and Codex. Replaces /init-project."
argument-hint: "[project | global [show|update|sync] [claude|codex|both]]"
allowed-tools: Read(*), Write(*), Edit(*), Glob(*), Grep(*), Bash(git log --oneline), Bash(git tag *), Bash(ls *), Bash(mkdir *), Bash(command -v *), Bash(claudron status *)
requires:
  - cli: claudron
    reason: "Optional — Step 6.5 vault detection only; every ladder branch degrades when absent and announces it with the standard notice in ../_shared/claudron-engine.md §3.1 (this is a soft dependency, not a functional requirement)"
---

# Initialize

> **Codex:** Read `../_shared/codex-tools.md` before following this skill. Apply its tool, root and dispatch mappings throughout.

Set up a project with standard clauDNA configuration: `CLAUDE.md`, `CHANGELOG.md`, `PROJECT_MISSION.md`, the `documentation/` planning structure, and the shared-docs seam (a `## Shared Documentation` section in CLAUDE.md — Step 6.5). Works for both new repos and existing projects that lack these files.

The files this user explicitly asks to initialize (`AGENTS.md`/`CLAUDE.md`, `CHANGELOG.md`, `PROJECT_MISSION.md`, setup templates, and the requested project scaffold) remain project-owned outputs at the selected project root. Follow `../_shared/orchestration-guide.md` §1 only for private intermediate research or a generated status report; do not relocate project instructions/config or user-authored files into session artifacts. If a status report is requested, persist its sanitized copy under `<artifacts>`; missing/conflicting/unverified native identity or permission denial means omit that persistence, with no cwd/operation fallback. No session-only report means no session allocation.

## Global developer preferences

Select this branch only when the user explicitly chooses `global` or asks to
manage their personal developer instructions. The default project invocation
remains unchanged; an explicit `project` also selects it. In global mode,
skip the project procedure (including Git, vault and project scaffolding).

- `global show` (or `global` alone) is read-only: identify which host(s) the user
  wants to manage and read only their actual user instruction files. Default
  to the current supported host; `both` explicitly includes both. On Cursor or
  an unknown host, require a Claude Code or Codex target rather than editing
  unrelated instructions. The normal paths are
  `~/.claude/CLAUDE.md` (Claude Code) and `~/.codex/AGENTS.md` (Codex); honor a
  configured host home when verified. Report missing files and useful
  differences without exposing unrelated private content.
- `global update`: interpret the user's requested behavioral change, identify
  the intended host(s), and preserve unrelated existing instructions. Add or
  replace only the authorized passage. Create a minimal file if absent and
  authorized. If a conflict changes the meaning of an existing rule, ask once.
- `global sync both`: compare the two hosts, identify matching and
  host-specific passages, then propose a minimal reconciliation of shared
  preferences. Do not copy the whole file blindly; require explicit approval
  of the source and destinations before writing; reuse an explicit choice in
  the current request without asking again. Preserve host-specific rules.
  There is no third copy, new settings store, or automatic synchronization.
- Resolve and verify each target before editing. Do not follow an unexpected
  symlink or alter managed instruction files. Do not modify permissions,
  sandbox rules, tool grants, provider accounts, keys, hooks, plugin settings,
  or runtime/session-store configuration. Never publish personal instructions
  to a repository or shared vault. A blocked host is reported, not bypassed.
- Re-read the exact targets after authorized edits; report the actual changes,
  any retained differences, and the need for a new host session to load them.
  A file update is not proof that an already-running session consumed it.
  Keep global instruction files user-owned, outside the repository.
  For operational plugin switches, use the existing configuration guide.

## Codex project target

On Codex, use `AGENTS.md` as the instruction target in Steps 1–3 and 7, with
`references/AGENTS_MD_TEMPLATE.md`. Read and preserve existing AGENTS.md and approved
CLAUDE.md instructions before offering additions; never replace or silently copy
a whole file over existing project policy. Fill only facts supported by the project
or user. Existing authorization to initialize and commit persists; ask only about
missing decisions or replacing existing instructions.

Do not create `.claude/rules`, `.claude/todo` or Claude notification configuration
on the Codex path. Use project-owned `.claudna/todo.md` only if a task file is needed.
The shared-documentation resolver still consumes the existing CLAUDE.md seam or the
declared environment root: do not claim that writing an AGENTS.md section changes
that contract. In Step 6.5, reuse a declared root; if absent, offer the existing
CLAUDE.md seam only within authorized scope, or leave it unprovisioned with a clear
next step. Never invent a second vault resolver or mutate a vault during setup.
Steps 4–6 still create ordinary project documentation. Claude-specific template,
cache and notification rules below apply only to the Claude Code target.

## Procedure

Follow these steps exactly in order.

### Step 1: Assess Current State

Scan the project root for existing configuration:

- `CLAUDE.md` — project instructions for Claude Code
- `CHANGELOG.md` — structured change history
- `PROJECT_MISSION.md` — project mission statement
- `documentation/planning/` — planning structure for skills
- CLAUDE.md `## Shared Documentation` section — the shared-docs seam (Step 6.5)

Also scan for signals about the project:

- `README.md` — project description, tech stack
- `package.json`, `Cargo.toml`, `pyproject.toml`, `*.xcodeproj`, `go.mod` — tech stack detection
- `.git/` — is this a git repo?
- Existing source directories — understand the project structure

Present findings:

```
Project Assessment
═══════════════════════════════════════════════════════
  Project root:    /path/to/project
  Git repo:        yes/no
  Tech stack:      [detected from manifest files]

  CLAUDE.md:            ✓ exists / ✗ missing
  CHANGELOG.md:         ✓ exists / ✗ missing
  PROJECT_MISSION.md:   ✓ exists / ✗ missing
  documentation/:       ✓ exists / ✗ missing
  Shared docs seam:     ✓ declared (<root path>) / ✗ not declared
═══════════════════════════════════════════════════════
```

If everything already exists, tell the user and ask if they want to align any of it to the clauDNA template. If none exist, proceed to Step 2. If some exist, note which will be created vs. skipped.

### Step 2: Gather Project Context

Consult [project principles](../_shared/project-principles.md). Identify existing
product, design and threat-model guidance and its owning path. Offer only
missing, useful project guidance within the requested scope; leave unknown
business/security choices explicit, and do not scaffold empty duplicates.

Ask the user these questions (skip any that are obvious from Step 1):

1. **Project name and one-line description**
2. **Key commands** — build, lint, test, dev server (whatever applies)
3. **Any known "gotchas"?** — things Claude should NOT do, common mistakes, domain-specific traps

Keep the interview short. If the codebase is readable, infer what you can and confirm with the user rather than asking from scratch.

### Step 3: Create CLAUDE.md

Generate `CLAUDE.md` using the template at [references/CLAUDE_MD_TEMPLATE.md](references/CLAUDE_MD_TEMPLATE.md).

**Customization rules:**
- Fill in the Project Overview section with real project details
- Populate the Architecture section by scanning the actual directory structure (use `ls` and `Glob`). Show the real tree, not a placeholder.
- Fill in Development Workflow with the actual commands from Step 2
- Fill in Commands Reference with the actual commands
- Add any gotchas from Step 2 to "Things Claude Should NOT Do"
- Keep all static sections (Workflow Orchestration, Core Principles, etc.) exactly as templated — these are universal
- Remove placeholder comments (`<!-- Customize -->`) after filling in — but leave the commented `## Shared Documentation` block alone; Step 6.5 owns it

**For large projects** (200+ lines after customization): Consider creating `.claude/rules/` files with `paths:` frontmatter to scope domain-specific rules to matching files. Keep CLAUDE.md under 200 lines — only universal rules and safety constraints.

**Cache efficiency guidelines** (these affect prompt cache hit rates across every API call). For detailed scoring criteria (PASS/WARN/FAIL for each check), see [cache-checks.md](cache-checks.md) in this skill directory.
- Static sections first, dynamic sections last. Add `<!-- Static sections above, project-specific sections below. Keep this order for prompt cache efficiency. -->` at the boundary.
- Keep CLAUDE.md under 200 lines (WARN). Over 350 lines is a FAIL — significant token cost per call.
- Don't add instructions to edit CLAUDE.md mid-session — defer edits to session boundaries (`/claudna:session handoff`).
- Don't add instructions to switch models or tools mid-session — both invalidate the entire prompt cache.
- If using `.claude/rules/`, ensure each file has `paths:` frontmatter (not `globs:`) to scope when each rule loads.

**Do NOT:**
- Leave `[bracket placeholders]` in the output
- Remove static sections the user didn't ask about
- Over-fill sections with speculation — empty with a note is better than wrong

### Step 4: Create CHANGELOG.md

Generate `CHANGELOG.md` using the template at [references/CHANGELOG_TEMPLATE.md](references/CHANGELOG_TEMPLATE.md).

**Customization rules:**
- If this is a new project, create a single `## [Unreleased]` section
- If the project has existing git history, create version sections from tags and populate with summaries of the commits
- Use `git log --oneline` and `git tag` to build history
- Follow the Keep a Changelog format: `### Added`, `### Fixed`, `### Changed`, `### Removed`, `### Refactored`
- Entry format: `- **Feature Name** — Description`

### Step 5: Create PROJECT_MISSION.md

If `PROJECT_MISSION.md` doesn't exist, create it. Use the project name and description from Step 2:

```markdown
# [Project Name] — Mission

[One-paragraph mission statement: what this project does, who it's for, what success looks like.]
```

If the user provided a clear description in Step 2, write a real mission statement. If not, create the stub and note that `/claudna:product-vision` will flesh it out. This file anchors `/claudna:product-vision` ideation and gives all skills a shared understanding of the project's purpose.

### Step 6: Scaffold documentation/

If `documentation/planning/` doesn't exist, create the standard planning structure. This is the shared directory layout that planning and audit skills write to (see `../_shared/documentation-standard.md` for the full spec).

Create these directories with `.gitkeep` files:

```
documentation/
├── planning/
│   ├── phases/.gitkeep
│   ├── tech_debt/.gitkeep
│   ├── security/.gitkeep
│   ├── access-paths/.gitkeep
│   ├── product-vision/.gitkeep
│   └── investigations/.gitkeep
├── decisions/.gitkeep
├── specs/.gitkeep
├── guides/.gitkeep
└── archive/.gitkeep
```

If `documentation/` already exists, scan for missing subdirectories and create only what's missing.

**Directory purposes:**
- `planning/` — project-owned docs explicitly exported by a user-selected `--output docs`; the default generated reports for `/claudna:audit`, `/claudna:product-enhance`, and `/claudna:product-vision` live in the owning session's artifacts. Existing project planning files are not moved by setup.
- `decisions/` — Architecture Decision Records (ADRs). Why we chose X over Y. Permanent, not archived.
- `specs/` — Technical specifications, API contracts, data schemas. Living docs.
- `guides/` — Setup guides, onboarding, runbooks. Living docs.
- `archive/` — Completed planning sessions moved here after all phases merge.

### Step 6.5: Shared Knowledge Seam

Provision the `## Shared Documentation` CLAUDE.md section — the root that `/claudna:recall` and `/claudna:index` resolve. The section format, `(claudron vault)` annotation semantics, and env-over-section precedence are contract-bound in `../_shared/documentation-standard.md` §10 — write exactly that format.

**Idempotency first.** If CLAUDE.md already has a `## Shared Documentation` section, show it and offer to update it by re-running the detection below — never write a second section. (The CLAUDE.md template ships the section as a commented placeholder — treat that as absent, and replace the commented block with the real section when writing.)

**Pre-ladder: an existing raw tree via env.** If `SHARED_DOCS_PATH` is set (`printenv SHARED_DOCS_PATH`) and no vault resolves in (a), the raw tree already exists — offer to write the unannotated section with *that* path and skip the ladder; never scaffold a new default beside an env-declared root.

Detect which of three states applies, in order:

**(a) Vault resolvable.** `CLAUDRON_VAULT_PATH` is set (check with `printenv CLAUDRON_VAULT_PATH`), or `claudron` is on PATH (`command -v claudron`) and `claudron status --json` reports a vault path. Write the section with the resolved path (prefer the `~`-relative form when it's under the home directory) and the `(claudron vault)` annotation:

```markdown
## Shared Documentation

~/vault  (claudron vault)
Cross-project knowledge lives here — see /claudna:recall.
```

Detection is read-only (`claudron status` is safe to run). **Print-not-execute for anything mutating:** never run `claudron init`, `claudron migrate`, or any other writing claudron command — show the command and let the user run it.

**(b) claudron present, no vault.** `claudron` is on PATH but no vault resolves (no env var, and `claudron status` exits non-zero with a stderr message — it never emits JSON on the no-vault path). Emit the standard degradation notice (`../_shared/claudron-engine.md` §3.1 — the `/claudna:init` row, `present-no-vault` wording), then print the remedy — do not run it, and do **not** scaffold a raw tree (it would shadow the vault the user is about to create):

```
claudron is installed but no vault is initialized. Run:

  claudron init ~/vault --personal

(the path is where your vault will live — pick your own; if the command is
rejected, the CLI has moved — `claudron --help` shows the current form) then
re-invoke /claudna:init — Step 6.5 will detect the vault and write
the CLAUDE.md section.
```

Offer to re-run this step's detection once the user has initialized.

**(c) No claudron.** Emit the standard degradation notice (`../_shared/claudron-engine.md` §3.1 — the `/claudna:init` row, `absent` wording) so the user knows a vault was looked for and not found, rather than inferring it from being offered a raw tree. Then offer the minimal raw-tree scaffold. Ask where the shared root should live, defaulting to the **stable absolute `~/shared`** — never a cwd-relative sibling like `../shared`, which fragments the store per parent directory. If the user picks a path *inside this repo*, warn once before proceeding: shared docs are cross-project by doctrine (documentation-standard §10) — an in-repo root silently scopes them to this repo. On yes:

1. Create `<root>/knowledge/<repo-name>/`, `<root>/planning/active/`, and `<root>/decisions/` (`mkdir -p`).
2. Invoke `/claudna:index <root> --recursive` to write the stub INDEX.md files — index is the sole INDEX.md writer; don't write them by hand.
3. Write the section into CLAUDE.md with the path only, **no annotation** (raw trees are INDEX-discovered):

```markdown
## Shared Documentation

~/shared
Cross-project knowledge lives here — see /claudna:recall.
```

In project mode, the scaffold is the only write this skill makes outside the project, and only at the path the user chose. If the user declines, skip the seam entirely and point at SETUP_GUIDE's "Claudron Integration" section for setting it up later.

### Step 7: Verify & Confirm

Show the user what was created:

```
Project Initialized
═══════════════════════════════════════════════════════
  Created:
    ✓ CLAUDE.md              (N lines — project instructions)
    ✓ CHANGELOG.md           (N lines — change history)
    ✓ PROJECT_MISSION.md     (N lines — mission statement)
    ✓ documentation/         (10 directories: planning, decisions, specs, guides, archive)
    ✓ Shared docs seam       (## Shared Documentation → ~/shared; raw tree scaffolded)

  Skipped:
    - CLAUDE.md (already exists)
═══════════════════════════════════════════════════════
```

Report the seam line as whichever Step 6.5 branch ran: the annotated vault section, the raw-tree scaffold + section, printed `claudron init` guidance (nothing written), or skipped.

Ask: **"Want me to commit these files?"**

If yes, stage only the created/modified files and commit with:
```
docs: initialize project configuration (CLAUDE.md, CHANGELOG.md, .claude/, documentation/)
```

A Step 6.5 raw-tree scaffold lives outside the repo — never stage it; only the CLAUDE.md section ships with the commit.

---

## Rules

- **Never overwrite existing files without asking.** If `CLAUDE.md` already exists, ask before replacing or merging.
- **Infer before asking.** Read the codebase first. Ask the user to confirm/correct, not to describe from scratch.
- **Keep static sections intact and ordered first.** The Workflow Orchestration, Core Principles, and Task Management sections are universal clauDNA conventions. They must appear before project-specific dynamic sections for cache efficiency.
- **Architecture must be real.** Scan the actual directory tree. Don't write a placeholder tree structure.
- **CHANGELOG must reflect real history.** Use `git log` and `git tag`. Don't invent entries.

---

## Optional: Notification Setup (macOS)

During Step 7, if the user is on macOS, mention notification options:

**iTerm2 (recommended):** Profiles → Terminal → check "Send notification when idle" (set idle time to ~5 seconds). iTerm2 will alert when any terminal tab is waiting for input.

**Hook-based:** The clauDNA plugin ships a notification hook in `plugin-hooks/hooks.json` that fires a macOS notification when Claude needs input. It activates automatically when the plugin is enabled.

**Manual trigger:** `osascript -e 'display notification "Message" with title "Claude Code"'`

**iTerm2 tab management tips:**
- Right-click tab → "Edit Tab Title" to name Claude sessions
- Right-click tab → "Tab Color" to color-code worktrees/tasks
- Profiles → General → Badge → `\(session.path)` for directory badges

This is informational context — do not block initialization on notification setup.
