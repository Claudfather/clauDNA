# Shared Orchestration Guide

## Cross-provider bounded work

`/claudna:delegate` uses the other provider's native CLI for consultation and execution under existing provider/account/billing authorization. [Isolated cleanup](../delegate/SKILL.md#isolated-cleanup) can use the same provider. Require recorded parent identity and a meaningful check. Delegate can prepare isolated editors from one caller checkpoint. Keep each editing checkout exclusive until observed exit. Parent acceptance is separate from worker completion and is recorded in the existing lifecycle. The launcher owns its small bookkeeping and automatic cleanup; the caller owns the workspace and its existing pipeline. No handoff directories/transcript copies, guessed process reaping or replacement workers. Same-host subagents remain a different surface.

**Codex:** Read `../_shared/codex-tools.md` before dispatch. Required independent review cannot be replaced by an inline self-review.

Shared reference for skills that use subagent orchestration to produce design documents. This file is not a skill — it has no `SKILL.md` and does not appear in skill listings. Skills reference it by telling subagents to read it from disk at `../_shared/orchestration-guide.md`.

---

## 1. Scratch Directory

All internal output belongs under the effective clauDNA root (`CLAUDNA_STATE_DIR` when configured, otherwise `~/.claudna`). Session-specific work belongs to the actual current native session. A read-only inline check needs no directory; `--output session` remains chat-only and creates no files. A dry run performs no allocation or other mutation.

### Native session allocation

Resolve the loaded package root using [`claudna-root.md`](claudna-root.md). Verify the current native SID and provider from the host's actual identity source, including agreement of available aliases. Pass both explicitly to the existing CLI:

```bash
python3 -B "<claudna-root>/lib/claudna/session_store" scratch \
  --session "<verified-native-sid>" --host "<provider>" --label workflow
python3 -B "<claudna-root>/lib/claudna/session_store" paths \
  --session "<verified-native-sid>" --host "<provider>" --kind artifacts --create
```

In the local Grok Build Agents Window use `--host grok-build` with the current shell’s `CURSOR_CONVERSATION_ID`. The allocator verifies the agent shell and matching files directory independently of worker availability. The same conversation can save a hold before dispatch, while a worktree is busy or after settlement. A launch never grants sharing access. Keep private selections private. Never substitute a Cursor ID or enable hooks.

Use the exact returned absolute paths as `<scratch>` and `<artifacts>`. Allocate scratch only when working files are needed and reuse the caller's allocation when nested. Resolve artifacts only when durable output is needed. The existing allocator makes unique private scratch beneath the native session; do not construct the allocation yourself.

If identity is absent, conflicting, or unverified, or ordinary filesystem permission denies allocation, report persistence as partial/unavailable and stop that write; do not fall back to `mktemp`, an OS temporary directory, a fabricated SID, cwd-derived identity, arbitrary latest session, or operation ID. Continue authorized read-only analysis in chat where possible. Missing evidence does not establish that a host is unsupported. Cursor remains hook-free. Native identity/write acceptance is required before merge/release; static instructions and executable fixtures are separate evidence.

**Working files go in `<scratch>`; durable deliverables go in `<artifacts>`.** Research bundles, command input files and intermediate drafts use scratch. Plans, reports, ledgers and selected sanitized evidence use artifacts. Generated documents default to `--output artifacts` and `/claudna:publish --to artifacts`, including with `--auto`; explicit source edits and selected docs/vault/GitHub/Notion exports retain their own authority. Never retain credentials, unselected private working trees, or copied host transcripts in durable artifacts or exports. Where an existing tool requires a credential-bearing input file, keep only the necessary private working copy in owned scratch and remove it through exact-owner finalization. Manual artifact writes work with capture off and do not synthesize lifecycle events.

Before writing content, create private directories (`0700`) and files (`0600`) using ordinary authorized tools; verify those modes. Never change global permissions to obtain access. For authorized content updates, helpers reuse `lib/claudna/session_store/fsio.py`'s existing same-directory atomic text writer; do not add a persistence layer. A new deliverable must not overwrite an unrelated existing artifact: use an unoccupied family/path or report a conflict. Finished scratch material goes through publish's selected, hash-verified, atomic no-replacement promotion. Existing canonical sources stay in place during exports; returned destinations go in current-owner private receipts.

Fill every delegated prompt with the actual absolute scratch/artifact paths, verified parent SID and provider, ownership of files, and the cleanup owner. Children borrow those paths; they do not allocate under their child identity or rediscover a latest session. Research agents write under `<scratch>/research/`; final plan/report agents write the designated private artifact family. A chat-only workflow returns content directly rather than creating intermediate files.

**Permissions note:** If the native allocation is refused, stop that write and say so. Do not broaden permissions or silently choose another location. File creation, private-mode setup, promotion and foreground finalization use the host's actual exposed tools under ordinary permissions.

**Disk-write capability:** Any delegated worker assigned to persist output must have an actual write capability; a read-only worker can research but cannot fulfill a disk-write assignment. In Claude Code, Explore agents (`subagent_type: "Explore"`) do NOT have the Write tool, while `general-purpose` subagents (`subagent_type: "general-purpose"`) have access to it. That role mapping is Claude Code-specific. Use Claude Code Explore only for fast, read-only searches; on Codex, follow the actual controls in `codex-tools.md` and verify the dispatched worker's available write capability instead of assuming Claude role names or tool mappings.

### 1.1. Finalize owned scratch before the terminal result

The workflow that created `<scratch>` owns finalization. A nested skill or subagent borrowing that root returns to its owner without deleting it. Reuse the existing run/session identity and result; do not create a cleanup ledger or copy transcripts.

On completion, no findings, all-duplicate output, blocked work or handled cancellation:

1. Wait for this run's writers to finish, or stop them through their actual owned handles and observe exit. Never delete beneath a live writer or infer ownership from a process name.
2. Preserve the deliverable in canonical artifacts and verify its hashes before cleaning working copies. Preserve canonical material on every outcome. If an explicit export fails, report it as blocked and keep the local artifact. If promotion has not been verified, retain scratch and report partial instead of deleting its drafts. Chat-only output creates no files; return its sanitized findings directly. A deliberate active handoff may retain the one root, with its exact path and next owner recorded in the existing handoff; it is not a terminal cleanup success.
3. Substitute only the **exact absolute scratch path returned by this run's `session_store scratch`**. Quote it, and run these as separate foreground calls. Never reconstruct a path, expand a glob or delete a caller's directory. Keep canonical artifacts outside scratch:

   ```bash
   rm -rf -- "<scratch>"
   test ! -e "<scratch>"
   test ! -L "<scratch>"
   ```

4. Observe every exit. Report cleanup in the existing result/receipt before its final emission. A denied or failed removal blocks a cleanup-complete claim; name the remaining owned path and failure. Do not defer an authorized deletion to a reminder for the user.

This finalizer applies to observed exits. An uncatchable process termination does not prove cleanup; do not add age-based scans, guessed recovery paths or background reapers to conceal that limit.

Only the owner that allocated the exact scratch may finalize it, after every writer child has actually exited. Borrowing children return cleanup to that owner. If the owner is unknown or a writer is still running, retain the scratch. Remove and verify only the exact returned scratch path; never remove the durable artifact directory or canonical files as scratch cleanup.

---

## 2. Research Agent → Disk Pattern

Research subagents (`general-purpose` type) write structured research to disk and return only a short summary to the orchestrator.

### What research agents write to disk

Each research subagent writes a research file to:

```
<scratch>/research/<slug>.md
```

Research file template:

```markdown
# <Research Topic>

## Summary
<2-3 sentence overview of findings>

## Affected Files
- `path/to/file.ext:line` — description of what's here
- `path/to/file.ext:line` — description of what's here

## Findings
<Detailed analysis, evidence, code snippets with file:line references, root causes>

## Severity
<Assessment relevant to the skill's domain — e.g., CRITICAL/HIGH/MEDIUM/LOW>
```

### What research agents return to the orchestrator

Return ONLY a 2-4 line summary. Example:

```
Scanned authentication flow. Found 3 issues:
- JWT secret hardcoded (src/auth.ts:12) — CRITICAL
- No rate limiting on login endpoint — HIGH
- Session cookies missing secure flag — MEDIUM
Full research: <scratch>/research/auth-flow.md
```

**The orchestrator MUST NOT read the full research files into its context.** The orchestrator uses these summaries for user-facing presentation tables only.

---

## 3. Plan Agent → Disk Pattern

Plan agents read research from disk, read this guide for quality standards, and write final docs into the current native session's private **artifact family** (`<artifacts>/<family>/`). Use §1's private modes and explicit ownership. The orchestrator validates the finished family through publish; a selected `documentation/` edition is an explicit export through `/claudna:publish`.

### Launch prompt template for Plan agents

The orchestrator constructs a prompt for each Plan agent that includes the following, with `<claudna-root>` filled in first (per `../_shared/claudna-root.md`; the Plan agent has no skill directory to resolve it against):

```
## Setup

1. Read <claudna-root>/skills/_shared/planning-standard.md — follow the Quality
   Standard and Phase Doc Structure exactly (docs are publishable docs:
   output-guide §3 frontmatter + the §4.1 body skeleton; the standard's
   content sections map onto it — see its mapping table).
2. Read the research file(s) at: <scratch>/research/<slug>.md
3. [Any skill-specific quality requirements, inlined by the calling skill]

## Task

Write a phase document for: <enhancement title>
Output path: <artifacts>/<family>/<NN>_<slug>.md
Parent native session: <verified-native-sid> | Host: <provider>
Scratch owner: <orchestrator>; return cleanup to the owner

## When done

Return ONLY a metadata summary in this format:
- Wrote: <output file path>
- PR title: <concise title>
- Effort: <Low/Medium/High> (<estimate>)
- Risk: <Low/Medium/High>
- Files modified: N | Files created: N
- Dependencies: <phase numbers or "None">
- Unlocks: <phase numbers or "None">

Do NOT return the full document content.
```

### Publishing the family (orchestrator step)

After all Plan agents complete, the **orchestrator composes the `00_` master** from their metadata summaries in the same private artifact family — the sole exception to "never write docs" (§6's first-15-20-lines allowance exists for this). Include output-guide §3 frontmatter in every family member. Validate the selected family with the default route:

```
/claudna:publish <artifacts>/<family>/ --to artifacts
```

Canonical files stay in place. If the user selects a repository edition, export that family with `/claudna:publish <artifacts>/<family>/ --to docs --dir documentation/planning/<subdirectory>/<session_name>_<YYYY-MM-DD>/`; choose `--dir` from documentation-standard §2. Other explicit adapters follow output-guide §1 and retain the canonical source plus a private receipt. A chat-only target has no family on disk.

Family mode validates `NN_*` phase docs against the full §4.1 skeleton and the `00_*` master under the presence-only exemption. Validation failure publishes nothing and preserves the authored material; it does not authorize scratch deletion.

### What the orchestrator MUST NOT do

- **MUST NOT write docs itself** — it does not have the research context or quality standards to produce adequate output. Always delegate to Plan subagents. (Sole exception: the `00_` master, composed from metadata summaries — above.)
- **MUST NOT write into `documentation/` directly** — placement goes through `/claudna:publish --to docs` (family mode), the single writer for that plane.
- **MUST NOT collect full doc content** from Plan agents into its context.
- **MUST NOT read finished docs** into its context (except the first 15-20 lines for header metadata if needed for the overview doc).

---

## 4. Quality Standards

See `../_shared/planning-standard.md` for the full quality standard. All plan output — phase docs, master docs, GitHub Issue bodies — must meet this standard.

Plan agents must read `planning-standard.md` from disk alongside this guide.

---

## 5. Phase Doc Structure

See `../_shared/planning-standard.md` for the required phase doc structure (9 mandatory sections). Skills with domain-specific sections specify those in their own SKILL.md — they layer on top of the shared structure.

---

## 6. Context Window Management

The orchestrator session is long-running and must stay within context limits. These rules prevent context blow-up:

### Launching Plan agents

- Launch ALL Plan agents in parallel using `run_in_background: true`
- Each Plan agent writes its output to the private artifact family via the Write tool
- Collect Plan agent completions via TaskOutput one at a time
- Each TaskOutput response contains only the metadata summary (not the full doc)
- After all agents complete, present the summary table to the user

### What NEVER enters orchestrator context

- Full research files from research subagents (they stay on disk)
- Full phase/remediation docs from Plan agents (they stay on disk)
- If the orchestrator needs to verify a doc was written correctly, read only the first 15-20 lines (the header/metadata section)

### Sequential collection pattern

Even with the disk-write pattern, collect agent completions ONE AT A TIME:

1. Launch all Plan agents in parallel with `run_in_background: true`
2. Collect agent 1 completion via TaskOutput (receives metadata only)
3. Collect agent 2 completion via TaskOutput (receives metadata only)
4. Repeat for each agent — one at a time, sequentially
5. Never collect multiple agent outputs in the same message

---

## 7. Permissions & Tool Usage

Use the host's actual exposed file tools under ordinary permissions. Read/Write tools are preferred for document content; Glob/Grep (or their native equivalents) handle discovery/search. The native session allocator, private-mode setup, atomic promotion and exact-owner finalizer in §1 require their documented foreground calls. Do not assume blanket permission from a skill's text: honor a refusal and report the unavailable write without changing grants.

- File tools must preserve §1's private modes; creating parents automatically is not evidence of `0700`/`0600`.
- Command input transport stays file-based per `SKILL_CONTRACT.md` §1.2: use documented adapters such as `--body-file` or `"$(cat <terms-file>)"`. Keep the latter as one quoted argument; file contents are not shell code.
- Delegated workers inherit ordinary host controls and the parent's explicit path/identity contract; no new global grants.
- Source edits and explicitly selected exports may write their authorized target. Internal working files never become project/package output.

### Shell operator restriction

Shell operators (`&&`, `||`, `;`, `|`, `2>&1`) in Bash commands break `allowed-tools` permission pattern matching. A command like `source venv/bin/activate && pytest` cannot match any wildcard pattern — the user gets prompted for manual approval on every invocation.

Rules for all skills:
- **Never chain commands with `&&` or `;`.** Make separate parallel Bash tool calls instead.
- **Never pipe output with `|`.** Run the command bare and read the result.
- **For Python virtual environments:** Use the venv's python directly — `./venv/bin/python -m pytest` not `source venv/bin/activate && pytest`.
- **For `cd`:** Use absolute paths — `python /path/to/app.py` not `cd /path/to && python app.py`.

**No exceptions.** Previous versions of this guide listed `source .env &&` and `cd <worktree> &&` as accepted, and they are not: both have clean alternatives — see below.

### Environment variables from `.env`

Skills that need credentials or config from `.env` must NOT use `source .env && command`. They must not Read `.env` for a credential either, nor put a value into a command. Instead:

1. **Let the tool read its own credentials** where it has a config: a libpq service or pass file (`psql "service=<name>"`), `~/.snowsql/config` (`snowsql -c <connection>`), `neon auth`, `vercel login`, the Railway CLI's config. CLIs such as `neonctl` and `vercel` also read `NEON_API_KEY` / `VERCEL_TOKEN` from the environment.
2. **When the value lives only in `.env`, hand it to the one command that needs it** through its environment, with the bundled reader: `python3 -B "<claudna-root>/scripts/env_from_file.py" .env VERCEL_TOKEN -- vercel whoami` (`<claudna-root>` per `claudna-root.md`). It reads the file as text, never runs it, and never prints the value. `env_from_file.py .env --has DATABASE_URL NEON_PROD_URL` names the first key that is set, without its value, so you can discover the variable name. A Postgres URL takes `=@libpq` (`env_from_file.py .env DATABASE_URL=@libpq -- psql -X -f <sql-file>`), which turns it into libpq's own variables (`PGHOST`, `PGPASSWORD`, …): psql does not read a URL from `PGDATABASE`. `--url-env DATABASE_URL` does the same for a URL already in the environment, and `--url-file <file>` for one a CLI wrote to a file.
3. **Write SQL, bodies and other text to a file in `<scratch>`** (§1) with the Write tool and pass the file (`psql -f`, `snowsql -f`, `--body-file`).

This eliminates the `&&` operator AND makes skills portable across projects that use different variable names.

### Working directory for worktrees/subagents

`cd` persists between Bash calls within a session. Run `cd /path/to/worktree` as the first Bash call, then all subsequent commands run from that directory. No `cd <path> && command` chaining needed.

For Python virtual environments, use the venv binary directly: `./venv/bin/python -m pytest` — never `source venv/bin/activate && pytest`.

### Redacting credentials in CLI output

Never quote raw infra/CLI output that could contain a credential into a finding, a report, or a returned summary. Prose masking ("show `sk-****`") has leaked live tokens — a Telegram bot token, then a neon API key — because it relied on the model remembering to mask and only illustrated the `sk-` shape.

Scrub deterministically with the bundled redactor, `<claudna-root>/scripts/redact.py`, with `<claudna-root>` resolved per `../_shared/claudna-root.md`. The disk-write pattern (§2) already writes findings to disk, so scrub the file **in place** — a bare command, no pipe (per the shell-operator restriction above):

```bash
python3 -B "<claudna-root>/scripts/redact.py" <findings-file>
```

Run it over any research or findings file that captured command output before that file is returned or published. What the redactor masks is exactly what `tests/test_redact.py` tests, one case per shape: vendor-prefixed keys, a value named by its context (a secret-named assignment, a secret flag, an auth header, `curl -u user:password`, a URL password), PEM private keys, and long mixed-case tokens. It leaves git SHAs, UUIDs, and `file:line` references intact, so a bare UUID-shaped or lowercase-hex token with nothing naming it passes through. It is idempotent — a redundant pass is harmless.

#### Before text is posted

Run the same command on every file whose text goes to GitHub or another place outside this computer: titles, bodies, edits, reviews and comments. Run it on the exact file that will be sent, after the last change to it.

- **It fails or is not found:** post nothing, and say that the check could not run.
- **It prints `masked` for a file:** a secret may have been in the text. Show the masked lines, never the value, and post only after the person says yes. A second run on the same file prints nothing; the yes is still needed. With nobody to ask (`--auto`, headless), stop and report `blocked`.
- **Exit 0 and no output:** post.

---

## 8. Archive Convention

Explicit repository editions follow this pattern per skill (reached via `publish --to docs --dir` — the registry in `../_shared/documentation-standard.md` §2; skills never *place finished docs* here directly. Documented exceptions: `/claudna:build`'s status-marker write-backs and its `git mv` archive move, which follow that standard's §5 and §6):

```
documentation/planning/<subdirectory>/<session_name>_<YYYY-MM-DD>/
```

Where `<subdirectory>` varies by skill or audit lens:
- product-enhance, product-vision, `audit design`: `phases/`
- `audit frontend-perf`: `performance/`
- `audit security`: `security/`
- `audit tech-debt`: `tech_debt/`

For an explicitly selected project/legacy docs source, when all phases are complete, the project session directory moves to:

```
documentation/archive/<session_name>_<YYYY-MM-DD>/
```

per `../_shared/documentation-standard.md` §6, which owns the procedure: `git mv`, then a terminal frontmatter `status:` on every doc. This is handled by `/claudna:build` — planning skills only generate plans, never archive them. Explicit canonical session artifacts instead become terminal in place under the source-guide contract; never move their family into repository archives.

---

## 9. Subagent Workflow Reference for Skills

When a skill's doc generation step (typically the final step) delegates to Plan subagents, include this reference instead of inlining the full workflow:

> **Follow the subagent workflow defined in the orchestration guide (`../_shared/orchestration-guide.md`):**
> - Plan Agent → Disk pattern (Section 3)
> - Quality standards and phase doc structure (`../_shared/planning-standard.md`)
> - Context window management (Section 6)
> - Archive convention (Section 8)
> - Pre-handoff adversarial review (`../_shared/pre-handoff-checklist.md`)
>
> Plan agents read research from the session's scratch directory, write final docs into the private artifact family (the orchestrator validates via `/claudna:publish --to artifacts`; selected exports retain that canonical family — §3), and return only a metadata summary.
>
> **The orchestrator MUST NOT write docs itself.** Always delegate to Plan subagents.

Skills that have domain-specific quality requirements or custom phase doc sections should specify those AFTER this reference block. The shared standards always apply; skill-specific additions layer on top.

### Alternative Output Targets

Skills default to `--output artifacts`, using the native session allocation in §1. `--output docs` and `--output github` are explicit exports of retained canonical documents. `--output session` is chat-only and creates no files. Every target receives the full analysis pipeline; `--auto` changes interaction only. Native/consumer acceptance remains a merge/release gate, not a claim established by this source contract.

Follow the output guide at `../_shared/output-guide.md` for target-specific formatting, deduplication, labels, and subagent workflow details.

---

## 10. Autonomous Mode (`--auto`)

Planning skills that support `--auto` can run fully non-interactively — no user gates, no questions, no confirmations. This enables rolling automated audits, scheduled reviews, and headless operation.

### What `--auto` means

When `$ARGUMENTS` contains `--auto`:

1. **Preserves the selected output target.** With no target, use `--output artifacts`. `--auto` changes interaction, not publication authority. GitHub issues and repository/vault editions require an explicit destination; `--output session` remains chat-only.
2. **Skip all user gates.** Do not ask for confirmation, scope selection, or approval. Proceed with sensible defaults.
3. **Scope from arguments.** The focus area must come from `$ARGUMENTS` (e.g., a directory path). If no scope is provided, scan the full codebase but limit findings to the top 10 most impactful.
4. **No Plan Mode.** Skip `EnterPlanMode`/`ExitPlanMode` — there's no deliberation phase when running autonomously. Go straight to scan → findings → selected output.
5. **Bail gracefully.** If the skill genuinely cannot proceed without user input (e.g., deployed URL required for the audit engine's design lens), retain available output in current-session artifacts (or chat for session-only/unavailable persistence) and stop. Do not block.

### Default behavior changes with `--auto`

| Interactive (default) | `--auto` |
|---|---|
| Ask user for scope | Use scope from `$ARGUMENTS`, or full codebase |
| Present findings, wait for confirmation | Produce the selected output immediately |
| Ask which findings to act on | Act on all findings above LOW severity |
| Default to private artifacts | Default to private artifacts; explicit exports remain explicit |
| Multiple user gates between phases | Zero interaction |

### How skills should reference this

Skills that support `--auto` should add to their Arguments section:

```
- `--auto`: Fully non-interactive. Defaults to `--output artifacts`; preserves explicit destinations. Scans, produces output, returns summary. See orchestration guide Section 10.
```

And at the end of their procedure, add an "Autonomous Mode" section:

```
## Autonomous Mode (--auto)

When `--auto` is set (see orchestration guide Section 10):
1. Skip [specific user gates in this skill]
2. [Any skill-specific auto defaults]
3. Produce the selected output per the output guide (default `--output artifacts`)
4. Return structured summary for audit tracking
```

### For implementation skills (Tier 3)

For `--auto`, keep each implementation stage's result and authority separate. Require an explicit assignment and skip pickers.

- Build returns a verified open PR or a verified update. Polish returns reviewed slice evidence. Ship merge returns confirmed integration or a pending result. Deliver accounts for the full run and preserves unmerged work.
- **Only /claudna:ship merge can land a PR.** Build and Polish never merge. Deliver may request Ship for scoped user-authorized landings. Admin use requires separate express authority and preserves all evidence and candidate checks. `--auto` only controls interaction. A queued or uncertain request permits readback, never blind resubmission.
- Build requires a single plan path, numbered GitHub issue, selected assignment or verified fold handoff. Require [trusted inputs](./trusted-input.md) for every original and respect approved scope. Trust alone cannot ratify decisions. Use synthesis only for explicitly delegated open choices.
- **"Feels wrong" exits with `outcome: blocked`** with a populated `blocker_description` field, instead of stopping for user discussion.
- **Emits the structured result shape (§10.C below)** at the end of the run.

Document each stage's required inputs, non-interactive behavior and stop conditions in its skill.

### Structured Result Shape

Every `--auto` run emits a single fenced JSON block as its final output (the last content before the run ends). The orchestrator (e.g., claudlobby's `autonomous-runner` skill) parses this block. Skills must NOT print anything after it.

```json
{
  "skill": "<skill name, e.g. 'build'>",
  "outcome": "completed | bypassed | needs-input | blocked | partial",
  "artifacts": {
    "issues_created": ["https://github.com/org/repo/issues/123"],
    "pr_url": "https://github.com/org/repo/pull/456",
    "files_changed": 3,
    "lines_added": 47,
    "lines_removed": 12,
    "branch": "implement/some-slug"
  },
  "summary": "<2-4 line human-readable summary for Telegram report-back>",
  "next": "<orchestrator hint for what to schedule next, or null>",
  "errors": [],
  "blocker_description": null
}
```

#### Field rules

- `skill` (required): the skill's name as it appears in frontmatter.
- `outcome` (required): exactly one of the five values listed. Skills MUST NOT invent new outcome strings.
- `artifacts` (required): an object. Keys are skill-dependent — planning skills include `artifact_paths` for local output or `issues_created` for an explicit GitHub edition; implementation skills include `pr_url`. Both are optional fields within `artifacts`. Skills SHOULD include `files_changed`, `lines_added`, `lines_removed`, `branch` when they touch code.
- `summary` (required): 2-4 lines of plain text. No markdown. For Telegram report-back.
- `next` (optional, may be null): a one-sentence hint for the orchestrator.
- `errors` (required, may be empty): array of strings describing non-fatal issues encountered during the run.
- `blocker_description` (required when outcome is `blocked` or `needs-input`; other non-completed outcomes may include it per the skill's contract; null on `completed`): one or two sentences explaining what blocks the work and what would unblock it.

#### Outcome semantics

| Outcome | Meaning | Retry safe? |
|---|---|---|
| `completed` | The declared endpoint is verified; artifacts, PR or issues exist as expected. | n/a (don't retry) |
| `bypassed` | Explicit decision not to work this item (heavy-refactor tripwire, scope-exceeded). | No — needs policy change |
| `needs-input` | Cannot proceed without a human decision (ambiguous design, conflicting plans). A comment was posted on the source. | No — needs human action first |
| `blocked` | Attempted work but couldn't complete due to environment failure or unresolved internal contradiction. | Yes in principle, but treat as suspect until investigated |
| `partial` | Some progress made, but not the full outcome. | Yes — followup needed |

#### Emission rules

- The JSON block MUST be the final output of the `--auto` run. No text after.
- The JSON block MUST be valid (parseable by `json.loads`).
- The block MUST be fenced with ```` ```json ```` (the language hint matters — orchestrators key off it).
- The skill SHOULD log the block to stdout, not to a side-channel.

### Skills that support `--auto`

| Skill | Auto-viable? | Notes |
|---|---|---|
| `/claudna:audit tech-debt` | ✅ Yes | Scan + selected output, no user input needed |
| `/claudna:audit security` | ✅ Yes | Scan + selected output, no user input needed |
| `/claudna:audit deps` | ✅ Yes | Asks nothing; a package whose source no file names isn't looked at |
| `/claudna:audit booby-traps` | ✅ Yes | Read-only sweep or focused spot check; finalizes owned scratch before its result |
| `/claudna:product-enhance` | ✅ Yes | Uses triage path (skip discovery/interview) |
| `/claudna:audit frontend-perf` | ✅ Yes | Requires page/flow in arguments |
| `/claudna:audit docs` | ✅ Yes | Global review mode, auto-fix stale docs |
| `/claudna:audit access-path` | ✅ Yes | Scan + selected output, no user input needed |
| `/claudna:product-vision` | ⚠️ Limited | Vision without user input produces generic ideas. Use only with tight scope. |
| `/claudna:audit design` | ❌ No | Requires screenshots, deployed URL, visual judgment |
| `/claudna:session` (handoff/resume/checkpoint modes) | ✅ Yes | Already implemented |
| `/claudna:build` | ✅ Yes | One verified PR or fold. |
| `/claudna:deliver` | ✅ Yes | Schedule eligible slices within authority. |
| `/claudna:polish` | ✅ Yes | Require native cleanup and independent approval. |
| `/claudna:ship merge` | ✅ Yes | Require separate landing authority and a current candidate. |
| `/claudna:weigh-development-paths` | ✅ Yes | **Composable.** Phase 1 adds `--auto` for chained use from `/build --auto`. Returns refined plan. |
| `/claudna:adversarial-review` | ✅ Yes | **Composable.** `--dispatch` mode is non-interactive when invoked from another skill. Returns structured critique findings. |

---

## 11. Shared Skill Reminders

The following rules apply to ALL orchestration skills. Skills should reference this section rather than restating these individually:

- **One PR per doc.** Each phase/remediation/fix doc maps to exactly one PR when implemented via `/claudna:build`.
- **This skill produces plans, not code.** Implementation is always handled by `/claudna:build`, which provides its own challenge round, verification, and PR workflow. Do NOT build, branch, or create PRs from planning skills.
- **Verification follows risk.** Every phase doc specifies proportionate verification and required project checks. Add or update tests when they protect a concrete behavior or regression; existing checks, static tracing, focused reproductions or manual evidence may suffice. Name the failure that additional coverage would catch. A missing corresponding test file is not itself a defect; state any remaining verification limits.
- **Documentation is non-negotiable.** Every phase doc must specify documentation updates. Code without docs is incomplete.
- **Respect existing architecture.** Enhancements and fixes should work *with* the system's existing patterns, not introduce alien abstractions.

---

## 12. Context Efficiency — Why These Patterns Work

Reference for skill authors. Understanding the "why" helps you make good decisions in situations these patterns don't explicitly cover.

### Prefix caching

The API caches the prompt by prefix — everything from the start of the request to each breakpoint. Order matters: **static content first, dynamic content last.** The actual order is: system prompt & tool definitions (globally cached) → CLAUDE.md (cached per-project) → session context (cached per-session) → conversation messages. Every pattern in this guide preserves that prefix.

### Model stability

Prompt caches are per-model. Switching models mid-session rebuilds the entire cache. Subagents launched via Task inherit the parent model automatically — this is correct behavior. Never recommend `/model` mid-session. If different-model work is needed, use a Task subagent (separate cache).

### Tool set stability

Tool definitions are part of the cached prefix. Adding or removing tools mid-session invalidates the cache for the entire conversation. Use `EnterPlanMode`/`ExitPlanMode` as tools (not tool swapping). For MCP tools, use `defer_loading: true` stubs — full schemas load on demand via `ToolSearch`.

### Compaction awareness

Long orchestration sessions can trigger compaction (automatic context summarization). The disk-write pattern defends against this: research and docs stay on disk, so the orchestrator context stays lean. Rules:
- Orchestrator must not read full research files or finished docs into its context.
- Research subagents return 2-4 line summaries; Plan agents return metadata only.
- If you need to verify a doc, read only the first 15-20 lines (header/metadata).

### Redundant reads

CLAUDE.md and MEMORY.md are already in the system prompt — the orchestrator must NOT re-read them. Subagents (Task tool) run in separate sessions and do NOT inherit the parent's system prompt content, so they DO need to read shared references from disk (e.g., this guide, CLAUDE.md if relevant).

---

## 13. Skill Priority Ordering

When multiple skills could apply to a task, invoke them in tier order. Process skills determine HOW to approach a problem. Planning skills determine WHAT to build. Implementation skills execute. Deployment skills ship. Skipping tiers leads to building the wrong thing or shipping unverified work.

### Priority tiers

| Tier | Category | Skills | Purpose |
|------|----------|--------|---------|
| 1 | **Process** | investigate-app, verify-completion | Establish approach, verify assumptions, gather evidence, debug |
| 2 | **Planning** | kindle, product-enhance, product-vision, audit (lens engine — lenses per `audit-lens-contract.md`) | Analyze what to build, identify gaps, produce design docs |
| 3 | **Implementation** | deliver, build, polish, review-work (changes/pr/multi-pr), ship (commit/pr/merge) | Execute plans, review code, commit and ship PRs |
| 4 | **Deployment & Ops** | modal, railway, vercel, neon, dbt (infra engines — verb modes per `infra-cli-contract.md`) | Deploy, monitor, query infrastructure |

**Utility skills** (session, capture, recall, claudron, find-skills, worktree, using-claudna) are not tiered -- they are invoked on demand for session management, not as part of a build workflow. (The former docs-review and repo-health utilities are now `docs` and `repo-health` lenses of the tiered `audit` engine.)

### Rules

- **Higher tiers first.** When a task could benefit from skills in multiple tiers, start with the lowest-numbered tier. Example: a bug report should invoke investigate-app (Tier 1) before build (Tier 3).
- **Within a tier, order does not matter.** Tier 1 skills can run in any order relative to each other.
- **Skipping tiers is allowed when inapplicable.** Not every task needs all four tiers. A simple deploy needs only Tier 4. A code review needs only Tier 3. The rule is: do not skip a tier that IS applicable.

---

## 14. No-subagent hosts — the inline sequential fallback

Sections 2, 3, 6 and 9 above assume the host can dispatch subagents: a Task/Agent-style tool taking a prompt and a `subagent_type`, plus the eight bundled agents in `agents/`. Not every host that loads `skills/` has that. A host may load `skills/` and ignore `agents/`; a surface may expose no subagent primitive at all. This section is the single fallback for that case.

**Subagent dispatch remains the primary path** — take this one only after the detection in §14.1 says the primitive is missing. Like the Claudron raw-tree paths (`claudron-engine.md` §4), the inline path is **frozen**: it exists so the skills still run, and no new capability lands on it.

### 14.1 Detection

Answer two questions before the first dispatch, cheapest first:

1. **Is there a dispatch primitive?** A tool that accepts a prompt plus an agent type and runs it in a *fresh* context. Absent → **no-subagent host**, use §14.2. Note that the *name* of the general-purpose type is host-specific (`general-purpose` on Claude Code); a host with the primitive under another name is not a no-subagent host, so use its name rather than falling back.
2. **Is the named agent loaded?** Only applies where a skill names a *bundled* agent from `agents/` instead of a built-in type — see §14.4.

Answer both by inspecting the tools available in the session. **Never probe by dispatching and seeing whether it fails** — a dispatch that errors may already have run something, and a retry then double-runs it.

### 14.2 The inline sequential path

Run the dispatched units yourself, in the main session, one at a time:

1. **Announce it once, before the first unit:** `No subagent dispatch available — running <N> <units> inline and sequentially in this session.` An unannounced inline run is indistinguishable from a parallel one in the transcript, and the independence caveat in §14.3 only reaches the reader if this notice does.
2. **Per unit, read only that unit's own instructions** (the lens file, the prompt template, the phase doc), do the work, then **write the result to disk at exactly the path the subagent would have written — same directory, same filename, same format.** This is the load-bearing rule: every downstream phase (collection, retry, aggregation, publishing) reads from disk, so honoring the disk contract is what lets those phases run completely unchanged.
3. **Do not read a finished result back** beyond what the dispatched path reads — typically the frontmatter or first ~15 lines (§6). The disk-write pattern's purpose survives the fallback only if this holds.
4. **Drop each unit's raw material before starting the next.** The findings are in the file; carrying the working context forward buys nothing and costs the window.
5. **Handle failure exactly as the dispatched path does** — record it, retry once where the skill's procedure retries once, and continue with partial results rather than aborting the run.

Order is the skill's own: keep a stated dispatch order where one exists, and otherwise run units in the order the skill lists them, so two inline runs of the same target are comparable.

### 14.3 What the inline path costs — state it, never paper over it

**Inline units share context, and no amount of care recovers what that loses.**

- **Independence is gone.** Parallel subagents each start clean, which is exactly why a panel of lenses produces genuinely different readings. Inline, unit N has already seen units 1…N-1, so its findings are anchored on theirs. A panel run inline is a sequence of one reviewer's passes, not a panel — so **any convergence verdict it produces is weaker evidence than the same verdict from dispatched lenses**, and must not be reported as equivalent.
- **Say so in the output.** Every report produced through this path carries one line: `Produced inline (no subagent dispatch available) — unit independence is reduced; findings share context.` Under `--auto` the same line goes into `errors[]` (§10.C) and the run still reports `completed` — a degraded result that is labeled is a result; an unlabeled one is a false claim.
- **Context pressure is real.** N units in one window can exhaust it where N fresh windows would not. Where the unit count is caller-controlled, run fewer units inline rather than truncating each one.
- **No parallel speedup.** Wall-clock cost is the sum of the units, not the maximum.

### 14.4 When a skill names a bundled agent

A skill naming a bundled agent from `agents/` (rather than a built-in type) must say what to do when `agents/` is not loaded. The ladder, in order:

1. **Dispatch the host's general-purpose agent with the bundled agent's instructions inlined.** Agent files are markdown — read `agents/<name>.md` and put its body into the prompt. This keeps the fresh context, which is the property worth preserving.
2. **No dispatch primitive either → run those same instructions inline** per §14.2.
3. **Never silently substitute** a different bundled agent, or a built-in type, for the one the skill named. Say which agent was asked for and what ran instead.

No skill in the canonical set names a bundled agent today — every dispatch uses a built-in type — so this is the rule for the next one, not a description of current behavior.

### 14.5 Which skills carry this fallback

| Skill | Dispatched unit | Inline fallback |
|---|---|---|
| `/claudna:ironclad` | one subagent per review lens (Phase 4) | run each lens inline in the Phase-3 table's order, writing `<scratch>/lenses/<lens>/result.md`; Phases 5–8 (collect, retry, aggregate, report) run unchanged off those files |
| `/claudna:adversarial-review` (`--dispatch`) | one critic subagent per review angle (Phase 5) | run each angle inline as a separate pass, aggregate per Phase 3, and emit the same `lens-result-contract.md` document |
| `/claudna:audit` (fan-out lenses) | research subagents per scan area | scan the areas one at a time, writing each area's findings to the scratch dir in the shape `subagent-prompts.md` specifies; the lens's aggregation step is unchanged |
| `/claudna:worktree` | one general-purpose agent per worktree | one worktree at a time, from the main session — which means the orchestrator does the work Step 3b reserves for subagents, so expect a permission prompt per command against the sibling directory. Never more than one worktree in flight, and if the prompts are not acceptable, say so and work serially on branches in place instead of pretending the isolation held |
| `/claudna:deliver` | ready slices | build one eligible slice at a time and report capacity limits |
| `/claudna:polish` | independent reviewers | report the missing independent verdict and hold. Inline assessment is advisory only |
| `/claudna:forge` (`--reforge`) | invoked by `/claudna:ironclad --loops` as a `--dispatch` subagent | run `--reforge` inline between cycles as an ordinary skill invocation; it reads the live Issue and writes the body, so nothing in it needs a fresh context |
