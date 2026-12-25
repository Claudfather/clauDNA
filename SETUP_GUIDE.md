# clauDNA Setup Guide

Read [CONFIGURATION.md](CONFIGURATION.md) before installing or configuring clauDNA. By default, active hooks on Claude Code and Codex save redacted prompt text locally. Claude Code also sends redacted conversation text to Claude for summaries that can incur charges. Automatic Codex summaries are disabled. Cursor has no hooks. Review opt-outs and optional features such as vault harvesting before opening a session.

For host-specific scope, install/update/removal, pin/rollback limits and retained
data, start with the [package support guide](documentation/guides/PACKAGE_SUPPORT.md).
Its generated catalog derives counts and prerequisites from the package sources.

The [storage ownership contract](documentation/guides/STORAGE_OWNERSHIP.md)
defines native-session artifacts and scratch, explicit standalone operations,
root relocation, privacy boundaries and the native capability gates. Allocation
does not enable session capture; the storage layout has shipped, while native
and consumer acceptance remain separate gates. Historical data is preserved.

## Cross-provider delegation

`/claudna:delegate run` supports Claude-to-Codex and Codex-to-Claude. It requires Python 3.9+, the destination's installed/authenticated native CLI (measured with Codex 0.162.1 and Claude 2.1.304), and the actual parent session recorded by clauDNA. It reuses native account/model/permission policy; no API key is required to install the plugin. Claude uses its native `--permission-prompts none` flag: unanswered permission requests are denied without a permission broker or launcher retry. Denied calls remain visible separately from native completion; parent checks must establish the required result before acceptance. No permission is broadened.

If Delegate reports that it could not resolve the Codex parent, run `python3 -B -S "<loaded-package>/scripts/delegate.py" preflight` from that thread. The check reads the current Codex identity and the matching record under `${CLAUDNA_STATE_DIR:-~/.claudna}`. A result of `parent_not_captured` with `capture_state: absent` means the thread ID was available and its lifecycle record was missing. Check the installed SessionStart store command in Codex's `/hooks` interface. If Codex marks it modified or untrusted, review and approve the command there, then run preflight in a fresh session on that same surface. A `ready` result confirms parent identity and capture. Worker launch, completion, acceptance and cleanup have their own receipts. An independently invoked Claude process requires its own evidence, including evidence of command expansion if native `/simplify` was requested.

Delegate prepares separate worktrees for parallel editors, a dirty caller or a parent continuing work. The editors share a starting commit from the caller's current checkout, including working changes and explicitly selected untracked files. See [parallel edits](skills/delegate/native-clis.md#parallel-edits) for scope and cleanup. In a shared worktree, multiple read-only consultations may run together. An editing job needs a clean worktree and exclusive access. Aliases, subdirectories and overlapping checkout paths share that protection. A conflicting request returns `busy` with the owning job and parent, without launching or queueing a worker. Provider-qualified child links and separate worker/acceptance/cleanup events appear through `/claudna:session show`/`timeline`, distinct from `/clear` continuity. The parent reviews and integrates worker edits. Dependency directories stay with the caller. Code and native provider history remain. The durable job record lives at `R/sessions/<parent-sid>/delegation/<job-id>.json`; `R/delegation/active.json` indexes the active jobs by ID and parent. A stable lock protects index updates.

Normal completion clears only the matching coordination pointer; durable payload and lifecycle evidence remain. SessionStart and the next invocation retry known-terminal cleanup even with capture/harvest off. Unknown execution, unresolved legacy full records, missing/mismatched payloads and orphans stay protected for explicit reconciliation; nothing is relaunched or age-deleted. Legacy full records are recognized without migration: only their known-terminal coordination slot can receive the existing exact-match cleanup. Missing parent history permits cleanup only when the durable payload still establishes observed terminal status. No cleanup runs while the host is absent. Delegate excludes native resume, Git integration, recovery archives and direct Claudron publishing. Parent verification remains required.

This guide is the deep-dive companion to [README.md](./README.md). The README covers the marketplace install (`/plugin install claudna@Claudfather`); this guide covers everything beyond that — recommended `settings.json` tweaks, headless provisioning for bots and CI, Snowflake key-pair auth, shell aliases, the Claude Code configuration hierarchy, and troubleshooting.

If all you need is "install clauDNA", read the README. Come here when something goes sideways or you want to understand *why* the defaults are what they are.

## Optional setup resources

The source tree and full maintainer package include these resources for real
setup. Plugin installation does not apply them to your project or user settings.
They are separate from the skills, agents and hooks selected by each host's
manifest; a packaged file is not necessarily a discovered or executed component.

| Resource | Purpose | How it takes effect |
|----------|---------|---------------------|
| [`project-template/`](./project-template/) | Starter project instructions and `.claude/` settings | Copy and adapt manually; `/claudna:init-project` uses its own generation templates for guided setup |
| [`shell/zshrc-additions.sh`](./shell/zshrc-additions.sh) | Optional worktree aliases and shell functions | Review and merge into your shell configuration yourself ([§6](#6-shell-configuration)) |
| [`snowflake/snowsql-config-template`](./snowflake/snowsql-config-template) | SnowSQL connection configuration template | Fill in your connection details and apply to your own SnowSQL configuration ([§5.5](#55-configure-snowsql)) |

The shell integration and SnowSQL template stay in their named root directories.
The plugin does not source the shell file, configure SnowSQL, or copy project
templates just because it is enabled. `.cursor/` configures contributor cloud
environments; `.cursor-plugin/` describes the consumer plugin.

---

## Table of Contents

- [Cross-provider delegation](#cross-provider-delegation)
0. [Upgrading from 0.1.x](#0-upgrading-from-01x) — read first if you previously installed via `install.sh`, `claudfather`, or `claudefather`
1. [Prerequisites](#1-prerequisites)
2. [Configuration Hierarchy](#2-configuration-hierarchy)
3. [Bootstrapping `~/.claude/settings.json`](#3-bootstrapping-claudesettingsjson)
4. [Headless / CI / Docker Provisioning](#4-headless--ci--docker-provisioning)
5. [Snowflake Key-Pair Authentication](#5-snowflake-key-pair-authentication)
6. [Shell Configuration](#6-shell-configuration)
7. [Claudron Integration](#7-claudron-integration)
8. [Telemetry](#8-telemetry)
9. [Troubleshooting](#9-troubleshooting)
10. [Appendix A: Boris Cherny's Key Tips](#appendix-a-boris-chernys-key-tips)
11. [Appendix B: Workflow Orchestration Principles](#appendix-b-workflow-orchestration-principles)
- [Codex workflows and continuity](#codex-workflows-and-continuity)
- [Checking host integration and automatic routing](#checking-host-integration-and-automatic-routing)
- [Storage ownership and qualification](#storage-ownership-and-qualification)

---

## 0. Upgrading from 0.1.x

**Skip this section if you've never installed clauDNA before.**

If you previously installed clauDNA via `install.sh` (or the sibling `claudfather` / `claudefather` projects), the install copied skills, agents, hooks, and a breadcrumb file directly into `~/.claude/`. Those copies will **shadow the marketplace plugin** unless you remove them — Claude Code resolves bare `/<skill>` invocations against `~/.claude/skills/` first, so the old version wins and you get silent double-installation.

claudna ships a skill that does this cleanup for you. The upgrade sequence:

```
/plugin marketplace add Claudfather/clauDNA
/plugin install claudna@Claudfather
/claudna:cleanup-legacy-install
/reload-plugins
```

What `/claudna:cleanup-legacy-install` does:

- Detects breadcrumb files (`~/.claude/.clauDNA-repo`, `~/.claude/.claudfather-repo`, `~/.claude/.claudefather-repo`).
- Enumerates the plugin's own skills/agents/hooks and finds matching-name files in `~/.claude/skills/`, `~/.claude/agents/`, `~/.claude/hooks/`. Files that match by name AND have identical content to the plugin's version are flagged as safe to remove. Files that differ are flagged for explicit per-file confirmation (so you don't lose anything you customized).
- Detects stale `statusLine` config pointing at `~/.claude/hooks/statusline.sh` and offers to either update the path to the plugin cache or remove the entry.
- Backs up the selected legacy files under `R/backups/legacy-install/<run>/` before removal. `R` is the effective clauDNA state root and `<run>` uses the verified Claude session identity. Follow the restore instructions reported by the cleanup skill for that backup.
- Leaves your `permissions.allow` entries alone — those were added by install.sh additively and are still useful in the plugin world.

If you'd rather do it manually, the affected paths are:

| Path | What it was |
|---|---|
| `~/.claude/.clauDNA-repo` | Breadcrumb pointing at the cloned repo |
| `~/.claude/skills/<name>/` | Copies of the 0.1.x skill set |
| `~/.claude/agents/<name>.md` | Copies of clauDNA agents |
| `~/.claude/hooks/<name>.sh` | Copies of hook scripts |
| `~/.claude/commands/clauDNA-sync.md` | Legacy sync command (removed in 0.2.0) |
| `~/.claude/docs/SETUP_GUIDE.md`, `~/.claude/docs/CLAUDE_MD_TEMPLATE.md` | Stale doc copies |

Don't bulk-`rm -rf` `~/.claude/skills/` or `~/.claude/hooks/` — those directories may contain files from other sources (your own skills, other plugins' headless installs, etc.). The skill's name-by-name matching is the safe path.

---

## 1. Prerequisites

### Required Software

Requirements depend on the host and features used. Install the host you intend
to use; Claude Code and zsh are not prerequisites for Codex or Cursor. The
[support guide](documentation/guides/PACKAGE_SUPPORT.md) describes each host's
scope and prerequisites.

| Software | Version | Purpose | Installation |
|----------|---------|---------|--------------|
| Claude Code | Latest | Claude host; also used by the summary runner when enabled (on by default) | `npm install -g @anthropic-ai/claude-code` |
| Git | 2.20+ | Git-based workflows and version control | `brew install git` |
| zsh | 5.0+ | Optional shell integration in §6 | Default on macOS |
| jq | Any current | Claude permission hook allow-pattern matching; without it the hook still runs its guards but approves nothing | `brew install jq` |
| Python | 3.9+ | Session store and permission-hook helpers; required by workflows that invoke them | `brew install python` |

### Optional (skill-specific)

| Software | Used By | Installation |
|----------|---------|--------------|
| dbt | `/claudna:dbt`, with project Snowflake credentials | Install for your dbt project |
| SnowSQL | Optional SnowSQL setup in §5 | Download from Snowflake |
| OpenSSL | Snowflake key-pair auth | Pre-installed on macOS |
| `gh` (GitHub CLI) | `/claudna:review-work`, `/claudna:heist`, GitHub-issue output modes | `brew install gh` |
| `psql` | `/claudna:neon` (query, branch, and info modes) | `brew install libpq` |
| `ruff` | Python auto-format hook | `pip install ruff` |
| `prettier` | JS/TS/MD auto-format hook | `npm install -g prettier` |

Skills only need the tools they invoke — install on demand, not up front.

---

## 2. Configuration Hierarchy

Claude Code applies settings by scope. For a conflicting scalar setting, the highest applicable level wins:

1. **Managed settings** delivered through the organization's managed file, device policy, or server settings.
2. **Command-line settings** supplied with `--settings` for this run.
3. **Project-local settings** at `<project>/.claude/settings.local.json`.
4. **Shared project settings** at `<project>/.claude/settings.json`.
5. **User settings** at `~/.claude/settings.json`.

Lists such as permission rules merge. For managed paths by platform and precedence exceptions, see [Claude Code settings precedence](https://code.claude.com/docs/en/settings#settings-precedence).

### What goes where

| Configuration | Location | Shared? | Examples |
|---------------|----------|---------|----------|
| Personal tools | `~/.claude/` | No | Snowflake auth, personal aliases |
| Team standards | `<project>/.claude/` | Yes (committed) | Project conventions, shared commands |
| Local overrides | `<project>/.claude/settings.local.json` | No | Machine-specific paths |

### Where claudna lives once installed

```
~/.claude/plugins/cache/Claudfather/claudna/<version>/
├── .claude-plugin/plugin.json     # declares "hooks": "./plugin-hooks/hooks.json"
├── skills/            # plugin auto-discovers; invocation namespaced as /claudna:<name>
├── agents/
└── plugin-hooks/      # named plugin-hooks/ to avoid a Claude Code bug deleting hooks/
    ├── hooks.json     # auto-wired on plugin enable (path declared in plugin.json)
    └── *.sh
```

Claude Code manages this directory itself — you should not edit files there. Updates land in a new version directory; old versions are kept for ~7 days before automatic cleanup.

---

## 3. Bootstrapping `~/.claude/settings.json`

The plugin install handles skills, agents, and hooks. It does **not** modify your personal `settings.json` — Claude Code intentionally doesn't let plugins write to user settings. Several recommended tweaks make claudna's skills run cleanly. Add the snippets below to `~/.claude/settings.json` once.

> **Format:** these are partial JSON snippets. Merge them into your existing `settings.json` rather than replacing the whole file. Any JSON tool (`jq`, your editor) can do this.

### 3.1 Recommended permissions

These reduce the number of permission prompts you'll see while claudna's skills work. Permissions are additive — adding these never removes anything.

The minimum set (most skills need these):

```json
{
  "permissions": {
    "allow": [
      "Read",
      "Write",
      "Edit",
      "Grep",
      "Glob",
      "WebFetch",
      "WebSearch",
      "Bash(git status *)",
      "Bash(git diff *)",
      "Bash(git log *)",
      "Bash(git show *)",
      "Bash(git branch *)",
      "Bash(gh pr view *)",
      "Bash(gh pr list *)",
      "Bash(gh issue view *)",
      "Bash(gh issue list *)",
      "Bash(ls *)",
      "Bash(cat *)",
      "Bash(head *)",
      "Bash(tail *)",
      "Bash(wc *)",
      "Bash(which *)",
      "Bash(pwd *)",
      "Bash(grep *)",
      "Bash(mkdir *)",
      "Bash(touch *)",
      "Bash(diff *)",
      "Bash(cp *)",
      "Bash(mv *)",
      "Bash(lsof *)",
      "Bash(test *)"
    ]
  }
}
```

Optional categories — add only the ones whose skills you actually use:

| Category | Add when using | Permissions |
|---|---|---|
| **Python** | Python projects, formatters | `Bash(python *)`, `Bash(python3 *)`, `Bash(pip *)`, `Bash(pip3 *)`, `Bash(pytest *)`, `Bash(ruff *)` |
| **Node** | JS/TS projects | `Bash(node *)`, `Bash(npm *)`, `Bash(npx *)`, `Bash(prettier *)` |
| **Data & Analytics** | `/claudna:dbt`, `/claudna:neon`, `snowflake-analyst` agent | `Bash(snowsql *)`, `Bash(dbt *)`, `Bash(psql *)`, `Bash(pg_isready *)` |
| **Infrastructure CLIs** | `/claudna:railway`, `/claudna:vercel`, `/claudna:modal` | `Bash(railway *)`, `Bash(vercel *)`, `Bash(modal *)` |
| **Browser Automation** | `/claudna:audit design`, `/claudna:qa` | `Bash(/Applications/Google*)`, `Bash("/Applications/Google*)`, `Bash(google-chrome*)`, `Bash(chromium*)` |
| **Auto-skill-approval** | Bots / cron / non-interactive runs | See "Auto-skill-approval" expansion below |

The clauDNA skills no longer pre-approve interpreters, package runners, or build/test tools — those run code the project defines, so a skill prompts before running one. The categories above are how *you* pre-approve them in your own settings if you accept that on your machine; prefer the narrowest form your workflow needs (an exact command or a read-only subcommand over a whole-family wildcard).

#### Auto-skill-approval expansion

For bots, cron, and non-interactive runs that invoke claudna skills programmatically, add `Skill(...)` rules to prevent permission prompts. **Anthropic's docs do not specify whether `Skill()` matches against the bare skill name (`session`) or the plugin-namespaced form (`claudna:session`).** To be safe, write both forms. Permission rules are additive — extra rules don't hurt.

```json
{
  "permissions": {
    "allow": [
      "Skill(session)",                    "Skill(session:*)",
      "Skill(claudna:session)",            "Skill(claudna:session:*)",
      "Skill(audit)",                      "Skill(audit:*)",
      "Skill(claudna:audit)",              "Skill(claudna:audit:*)",
      "Skill(product-enhance)",            "Skill(product-enhance:*)",
      "Skill(claudna:product-enhance)",    "Skill(claudna:product-enhance:*)"
    ]
  }
}
```

Extend the list for any other skills your bot invokes. If empirical testing confirms which form Claude Code actually matches, this section will be tightened in a future release.

### 3.2 statusLine (optional)

The plugin ships a `statusline.sh` that shows branch, lines changed, model, and context %. Claude Code doesn't support plugins shipping a statusLine declaration, so you wire it in your own `settings.json`:

```json
{
  "statusLine": {
    "type": "command",
    "command": "bash ${HOME}/.claude/plugins/cache/Claudfather/claudna/<version>/plugin-hooks/statusline.sh"
  }
}
```

Resolve `<version>` with: `ls -d ~/.claude/plugins/cache/Claudfather/claudna/*/ 2>/dev/null | sort -V | tail -1`

> **Known friction:** the version segment (`0.2.0`) is **hardcoded** because the plugin cache path includes the version. Every claudna release bump leaves this path pointing at a stale (or pruned) version directory, and the statusLine silently stops rendering. Workarounds, none of them great:
>
> 1. **Update the path on every `/plugin update`** — a `sed` / `jq` one-liner in your post-update routine. Simplest. The path you want is `~/.claude/plugins/cache/Claudfather/claudna/<latest-version>/plugin-hooks/statusline.sh`.
> 2. **Symlink to a stable path** — `ln -sfn ~/.claude/plugins/cache/Claudfather/claudna/<version>/plugin-hooks/statusline.sh ~/.local/bin/claudna-statusline.sh` and point the statusLine command at the symlink. You still re-run the symlink command on every plugin bump, but the statusLine entry in settings.json stays stable.
> 3. **Copy `statusline.sh` to a path you control** — `cp ~/.claude/plugins/cache/Claudfather/claudna/<version>/plugin-hooks/statusline.sh ~/.claude/hooks/claudna-statusline.sh` and point statusLine there. Frozen version (won't pick up improvements) but zero maintenance.
>
> Anthropic hasn't shipped a plugin-shipped statusLine surface yet (`statusLine` in `plugin.json` is not honored), so until they do, one of the three options is unavoidable.

### 3.3 Sandbox (recommended)

Sandbox configuration eliminates ~84% of permission prompts by auto-approving Bash commands that run inside the project directory (sandboxed) while leaving cross-directory commands and Read/Write/Edit tools subject to your normal `permissions.allow` rules:

```json
{
  "sandbox": {
    "enabled": true,
    "autoAllowBashIfSandboxed": true,
    "allowUnsandboxedCommands": true,
    "excludedCommands": []
  }
}
```

If the active sandbox blocks workspace scratch, check the exact state root and native-session path returned by the allocator. Skill scratch lives under `R/sessions/<native-sid>/scratch/`, where `R` is the absolute `CLAUDNA_STATE_DIR` or `~/.claudna`. Grant only the path the selected workflow needs. When ownership or ordinary write permission is unavailable, that workflow reports scratch unavailable. See [storage ownership](documentation/guides/STORAGE_OWNERSHIP.md#manual-allocation).

### 3.4 Plugin-provided hooks (no action required)

These ship with the plugin (`plugin-hooks/hooks.json`) and auto-wire on enable:

- `pretooluse-permissions.sh` — PreToolUse, `Bash` (permission expansion)
- `auto-format.sh` — PostToolUse, `Write|Edit` (Python: layout only, and only where the committed file is already in ruff's default style; every formatter change is reported to the session)
- `notify.sh` — Notification
- `precompact-reflect.sh` — PreCompact (the capture prompt, §3.5)
- `session-start.sh` — SessionStart, `startup|clear` (the briefing, §3.6)
- `session-store.sh` (§3.7) — SessionStart, PreCompact and SessionEnd (5 s timeout); async on UserPromptSubmit, PostToolUse (`Skill`) and PostToolUseFailure
- `telemetry-emit.sh` (§8) — async on PostToolUse and PostToolUseFailure, both `Skill`

You don't need to add anything to `settings.json` for them. To verify they're firing, run `/plugin list` and confirm `claudna` is enabled, then edit a committed `.py` file that is already in ruff's default style so that one line is not (for example `x = {'a':1}`): `ruff format` reformats that line, and the session is told which line changed. A `.py` file that is not in that style, or has no committed version, is left as written.

### 3.5 PreCompact capture hook

Claude Code's clauDNA fallback prompts for capture when it holds the compaction role. With a compatible, registered Claudron hook pack, Claudron owns the prompt. See [hook stacking](#74-hook-stacking-with-claudrons-session-loop).

When the fallback holds the role, it blocks the first attempt and requests `/claudna:capture`. It records that request in `R/sessions/<native-sid>/hooks/reflected`. The retry consumes the marker and permits compaction. The marker records a prompt, and capture completion needs its own evidence.

**Opt-out:** Set `CLAUDNA_PRECOMPACT_REFLECT=0` to disable clauDNA's compaction prompt. A separately installed Claudron hook follows its own policy.

| Context | Default | How to change |
|---------|---------|---------------|
| Interactive users | **On** | Set `CLAUDNA_PRECOMPACT_REFLECT=0` to disable |
| Fleet bots | **On** | Set `CLAUDNA_PRECOMPACT_REFLECT=0` in bot.conf to disable |

---

### 3.6 SessionStart briefing (on by default)

Every supported interactive session opens with a short context briefing injected by `plugin-hooks/session-start.sh`: current branch and tree state, an available scoped handoff summary from the session store, and your open PRs — plus a directive telling the agent to synthesize a 1–2 sentence warm start instead of greeting you cold. Continuity requires a verified native session identity and is resolved through scoped references; a source edit or hook fixture does not establish native host acceptance. It is context for the agent, not terminal output.

- **Disable it** with `CLAUDNA_SESSION_BRIEFING=0` (same pattern as `CLAUDNA_PRECOMPACT_REFLECT`).
- **Bots / CI / `claude -p`:** set `CLAUDNA_SESSION_BRIEFING=0` to suppress the briefing (§4.4). Startup still reconciles known-terminal delegations independently of this setting.
- PR and review-request lookups require `gh` and session-owned scratch. The hook wraps those reads with `timeout` when that command is available. Unavailable lookups omit the corresponding context.
- Claude Code and Codex share a daily check for the latest stable [clauDNA release](https://github.com/Claudfather/clauDNA/releases/latest). It uses `gh` with a two-second timeout and caches the result, including failures, for 24 hours across projects. If the loaded version is older, the briefing asks the coordinator to offer an upgrade at most once per host in 24 hours. Delegated workers skip the check. Set `CLAUDNA_UPDATE_CHECK=0` to disable just this lookup.
- The hook cannot see marketplace pins. The coordinator should skip offers for known pins and obtain explicit approval for updates or pin changes. The hook never installs anything or changes trust. After a Codex upgrade, [review SessionStart and verify Delegate in a fresh chat](documentation/guides/PACKAGE_SUPPORT.md#review-sessionstart-after-an-upgrade).
- When the session store has harvested (§3.7), the briefing adds one `Memory:` line with the last run's result, so a harvest that stopped working gets noticed.
- When your work sits on a local default branch that is behind its remote (you are on it, or on a branch built on the old one), the briefing says by how much and how old the newest record of the remote branch in your checkout is. It asks the agent to say so before it changes files, then go on, and to pull, merge or rebase only when you or the project's own rules ask for it. On the default branch with nothing known to be missing, it says the branch may be behind once that record is seven days old or more. In a clone with no record of a later fetch or push of that branch, the time of the clone counts. Git keeps only the newest fetch, so after a later fetch of another branch alone the age shown can be older than your last fetch of this one. The hook only reads what your checkout already holds; it never fetches, pulls, merges or rebases. It says nothing on a detached HEAD, in a shallow clone, without a remote named `origin`, when it cannot tell which branch is the default, or when its reads take longer than one to two seconds.

### 3.7 Session store (capture and summaries on by default, harvest opt-in)

`plugin-hooks/session-store.sh` records each session's boundaries in `~/.claudna/sessions/<session-id>/`: when it opened and closed, and where each compaction cut it into segments (byte ranges of Claude Code's own transcript). It keeps no copy of the transcript. The [original design](documentation/specs/2026-09-28-session-store-design.md) preserves historical rationale; current defaults are described below.

**New sessions automatically capture redacted prompt text.** This includes interactive sessions, headless sessions and bots on Claude Code and Codex. Draft harvesting into a vault is opt-in: a session harvests only when it opens with `CLAUDNA_HARVEST=1`. Capture choices are recorded when the session opens, together with its vault (`CLAUDRON_VAULT_PATH`, if set), so a worker started by another session cannot override a recorded opt-out. Resumes preserve recorded choices unless explicitly changed at that opening. Historical sessions retain their previous summary/harvest policy; upgrading does not backfill them. Cursor remains hook-free and does not provide this capture.

**Codex summaries are disabled.** A recorded summary preference does not authorize another provider. The hook records `summary.skipped` with reason `disabled` for an otherwise eligible Codex segment. Older completed summaries remain readable. Explicit cross-provider delegation is separate.

On Claude Code with summaries enabled, a detached worker summarizes each segment after it is sealed (at session end, and after a compaction has happened). The worker makes one `claude -p` call with Haiku, with no tools and no settings, and sends it only the user and assistant prose, redacted; a segment re-sealed while the worker runs takes up to 3 calls. It writes `seg-NNN/summary.json`, the segment's story plus typed knowledge blocks, redacted again. When [Claudron](https://github.com/Claudfather/Claudron) is installed, a detached **harvest** at SessionStart writes those blocks into the session's own vault as `maturity: draft` notes through `claudron capture --vault`, each title prefixed `(unverified)`. Sessions outside a git repo are not harvested. `/claudna:recall` shows drafts in a separate **Unverified** block, and a person promotes or discards them.

**Claude Code model usage** — summaries automatically make a Haiku call on your Claude account per segment; cost depends on transcript size and account billing. The redacted user/assistant prose is sent to the Claude model provider; stored artifacts stay local and the plugin adds no analytics upload. Set `CLAUDNA_SESSION_SUMMARY=0` before opening a session to disable these calls. The summarizer runs with `--setting-sources ""`, so it doesn't load an `apiKeyHelper` from your settings. The child authenticates with whatever else Claude Code finds (a stored login, or `ANTHROPIC_API_KEY`), which may be a different account. Missing CLI/authentication is recorded as a summary failure; retryable failures have at most 3 attempts in all. Helper-only authentication has not been verified.

Before opening a session, review [Session data and background work](CONFIGURATION.md#session-data-and-background-work) for defaults, opt-outs and the legacy handoff setting (`CLAUDNA_HANDOFF_LEGACY_COPY`).

- **What it never does:** it never writes to the vault except through `claudron`, never writes to git (it reads the branch and HEAD once, at SessionStart), never prints into your session, and never blocks. It always exits 0.
- **Sessions that never ended:** a crash or a kill skips SessionEnd and leaves a session open. About every 6 hours, a SessionStart starts a detached sweep. It closes up to 5 sessions that have sat idle for `CLAUDNA_UNCLOSED_AFTER_H` and whose owning agent process is gone, and marks them `abandoned`. Their last segment is summarized only if its recorded policy permits it and the host has an automatic runner. A session that recorded no process id is never closed automatically. `python3 -B "<plugin>/lib/claudna/session_store" sweep --dry-run` lists the candidates, and `seal <session-id>` closes one by hand. A worker or manual `seal` cannot override a recorded summary opt-out.
- **For fleet tooling:** each opening SessionStart rewrites `<state root>/entrypoint.json` (`$CLAUDNA_STATE_DIR`, default `~/.claudna`), naming the store's entrypoint, plugin version and agent CLI. A consumer runs the store by contract instead of guessing a plugin-cache path (spec §8). `session export --include-skipped` includes status items for final segments without a summary; private segments and sessions never export.
- **`/clear` lineage:** the session a `/clear` starts records the one it cleared (`parent_sid`), and every session in that chain shares one `chain_id`.
- **Looking back:** `/claudna:session list`, `show <id>`, `timeline <id>` and `failures [--group]` read what the store recorded. `failures --group` shows which tool errors recur across sessions. Each session's rolled-up summary is `sessions/<id>/summary.json`.
- **What the background work did:** `python3 -B "<plugin>/lib/claudna/session_store" runs` lists the summarizer, harvest and sweep runs, newest first, from `~/.claudna/runs/runs.jsonl`.
- **Pipeline health:** `python3 -B "<plugin>/lib/claudna/session_store" health --json` reads the existing store, worker receipts and draft review decisions. It reports recorded capture choices (including unknown historical choices), final summary states, ready/unacknowledged harvest segments, their age relative to this process's retention settings, and failures in retained worker runs. The `automatic_summary_policy` counts distinguish recorded opt-outs from sessions without an eligible provider. They describe current runner availability for recorded choices, not the cause of a historical skip. It launches no worker and writes nothing. `observed` means evidence was read, not that every host or provider is healthy; `no_evidence` is not success. The command exits 0 when the read completes even if warnings need attention. Run `runs --kind summarize --json` or `runs --kind harvest --json` for causes. Harvest is triggered by later SessionStart events, not a continuously scheduled daemon. A backlog near the age cap needs investigation before the next sweep can retire its data.
- **Draft quality:** health counts explicit review decisions per draft revision; repeated records for the same revision count once. Acceptance is promoted / (promoted + discarded), excluding kept/undecided revisions, and is null when there are no decisions. It is a selected review sample, not an automatic correctness measure or a skill score. Review source evidence for factual claims, distinguish durable learning from transient inventory, and discard unsupported generalizations. Successful summarization and harvesting prove transport, not truth.
- **Reviewing drafts:** when harvest has written drafts, SessionStart shows a `Memory, to review:` line. `/claudna:capture --review` walks you through them, most-reinforced first: promote, discard or skip each one. Nothing is promoted without you.
- **Retention** — The background sweep can delete a final segment's directory once seven days have passed since sealing (`CLAUDNA_RETAIN_ACKED_DAYS`) and all registered consumers have acknowledged it. At 30 days since sealing (`CLAUDNA_RETAIN_DAYS`), the sweep can delete it even without acknowledgement. Set the age cap to `0` to require acknowledgement. Each `session export --ack` caller registers as a consumer. For eligible sessions opened with `CLAUDNA_HARVEST=1`, harvest counts as a consumer from the first segment. Completed summaries remain in the session's rolled-up summary.
- **Keeping one session out** — `python3 -B "<plugin>/lib/claudna/session_store" private <session-id>` suppresses subsequent activity, skill telemetry, summaries and harvest while set. Earlier records remain. Read the [privacy implications of clearing the mark](CONFIGURATION.md#session-data-and-background-work) before using `--off`.
- **Activity:** each segment can record prompts and skill observations in `seg-NNN/events.jsonl`. Claude Code also records failed and interrupted tool calls. Those events contain the tool, exit status, a normalized redacted signature, and a transcript pointer when available. Codex's declared PostToolUse handler is scoped to Skill. See the [host support table](documentation/guides/PACKAGE_SUPPORT.md#declared-support).
- **Skill evidence:** Claude's native `Skill` result records an invocation automatically; `ok` means the tool result, not successful execution of the whole procedure or its task. Failed Skill calls retain their skill name on `tool.failed`. The default local store does not depend on `CLAUDNA_TELEMETRY=1`. A missing telemetry file does not mean local recording is off.
- **Privacy:** prompt text is redacted and capped at 500 characters; `CLAUDNA_CAPTURE_PROMPTS=0` keeps only its length and identifiers. Free text the store keeps, and everything the summarizer sees, goes through the credential redactor first. Summaries also pass an instruction screen (`lib/claudna/screen.py`): text shaped like an injected instruction is kept out of what harvest drafts and the review digest offers. It catches attack shapes, not lies, so drafts stay unverified until you promote them. Directories are `0700` and files `0600`.
- **When something breaks:** attributable errors, permissions logs, reflection markers and summarizer stderr live in `R/sessions/<native-sid>/hooks/`. Without a usable identity/import, `R/hooks/` retains fixed error classes and counts only. Whole-store harvest/sweep stderr is replaced by a bounded failure code. Health reports counts without copying payload or private identities; inspect the owning files locally. `python3 -B "<plugin>/lib/claudna/session_store" check <session-id>` validates a session's files. Existing old logs remain untouched by relocation.
- **Removal:** uninstalling the plugin leaves `~/.claudna/` in place, so session history survives a reinstall. Delete that directory to remove it.
- **Upgrading from 0.21.x:** earlier versions kept hook state in `${XDG_STATE_HOME:-~/.local/state}/claudna/`. Nothing reads it any more. Its `permissions.log` holds whole command lines, so delete that directory by hand.

## 4. Headless / CI / Docker Provisioning

Before the first launch, review [capture and model costs](CONFIGURATION.md#session-data-and-background-work). Default prompt capture and automatic Claude summaries also apply to unattended runs.

Claude Code's `/plugin install` is interactive, but plugins can be auto-installed on session start by combining declarative settings with an environment variable. Use this pattern for bots, CI runners, and Docker images.

### 4.1 Settings template

Drop a `settings.json` like this into the image / runner's `~/.claude/`:

```json
{
  "extraKnownMarketplaces": {
    "Claudfather": {
      "source": { "source": "github", "repo": "Claudfather/clauDNA" }
    }
  },
  "enabledPlugins": {
    "claudna@Claudfather": true
  },
  "permissions": {
    "allow": ["Read", "Write", "Edit", "Bash(git status *)", "Bash(git diff *)", "..."],
    "defaultMode": "acceptEdits"
  }
}
```

The `"source": { "source": "github", ... }` nesting is **not a typo**. The outer key `"source"` is the field name on the marketplace entry; the inner `{ "source": "github", "repo": "..." }` is the [source descriptor](https://code.claude.com/docs/en/plugin-marketplaces) — `"source"` here is a discriminator naming the source type (`github`, `url`, `git`, etc.), and `"repo"` is the repo identifier for that type. Both keys are required by the Claude Code marketplace schema. If this looks ugly, blame the schema, not the docs.

Add whatever `permissions.allow` entries the bot needs. For locked-down CI, use `"defaultMode": "dontAsk"` which denies anything not on the allow list (plus the built-in read-only command set).

### 4.2 Launch command

Set `CLAUDE_CODE_SYNC_PLUGIN_INSTALL=1` before invoking Claude Code. The plugin auto-installs before the first turn:

```bash
CLAUDE_CODE_SYNC_PLUGIN_INSTALL=1 \
    claude -p "your prompt here" --allowedTools "Bash,Read,Edit"
```

Pass the selected settings explicitly for a scoped plugin run:

```bash
CLAUDE_CODE_SYNC_PLUGIN_INSTALL=1 \
    claude -p "your prompt" --settings ./bot-settings.json --allowedTools "Read"
```

Use ordinary `-p` for workflows that rely on installed plugins or hooks. Claude Code's [bare mode](https://code.claude.com/docs/en/headless#start-faster-with-bare-mode) skips installed plugin discovery and suppresses plugin hooks, including hooks in explicitly loaded plugins.

### 4.3 Updates

Third-party marketplaces (which Claudfather is) **do not auto-update by default**, even with `FORCE_AUTOUPDATE_PLUGINS=1`. To pick up new claudna versions, run the update explicitly:

```bash
claude plugin update claudna@Claudfather
```

Wire this into your bot's startup script or a deploy hook so each run gets the latest published version. If you instead need to hold a specific version, use the pin recipe below (§4.3.1) — it works for interactive users and bots alike and supersedes the older advice of editing the `version` field in the marketplace listing.

### 4.3.1 Pinning to a version, and rolling back

Consolidation releases (0.7.0 onward) **remove** superseded skills — their capabilities move into engines with modes, and `Replaces /old-name` breadcrumbs on the successors carry the mapping. If a release breaks your workflow, or you need old skill names for a while longer, pin:

1. **Create a local marketplace directory** — Claude Code adds local marketplaces by *directory*, not by file, and the manifest requires an `owner` object. Make a directory (say `~/claudna-pinned/`) containing `.claude-plugin/marketplace.json`:

   ```json
   {
     "name": "Claudfather-pinned",
     "owner": { "name": "you" },
     "plugins": [
       {
         "name": "claudna",
         "source": { "source": "github", "repo": "Claudfather/clauDNA", "ref": "v0.6.1" }
       }
     ]
   }
   ```

   Release tags are listed at <https://github.com/Claudfather/clauDNA/releases> — `v0.6.1` is the last pre-consolidation version. (`ref` pins the git ref; if you set both `ref` and `sha`, `sha` wins.)

2. **Install from the pinned marketplace:**

   ```bash
   claude plugin marketplace add ~/claudna-pinned
   claude plugin install claudna@Claudfather-pinned
   ```

3. **Unpin when ready** — this is the step that matters. A pin left in place forever is how installs strand (release 0.5.0 removed a repo-side pin for exactly that reason: consumers had been silently frozen at 0.2.0 while the plugin moved on). To return to the live channel:

   ```bash
   claude plugin uninstall claudna@Claudfather-pinned
   claude plugin marketplace remove Claudfather-pinned
   claude plugin install claudna@Claudfather
   ```

Treat pinning as a temporary hold with a planned exit, never a permanent posture.

### 4.4 Dockerfile sketch

```dockerfile
FROM node:20-bookworm
RUN npm install -g @anthropic-ai/claude-code

# Copy the bot's pre-baked settings (marketplace + enabledPlugins declarations
# from §4.1, plus whatever permissions and defaults the bot needs).
COPY bot-settings.json /root/.claude/settings.json
# Suppress the SessionStart briefing in this headless image (see §3.6).
ENV CLAUDNA_SESSION_BRIEFING=0

# Pre-install claudna at image *build* time so cold container starts don't
# pay the marketplace-clone + install cost on every container boot.
RUN claude plugin marketplace add Claudfather/clauDNA && \
    claude plugin install claudna@Claudfather

# Set ANTHROPIC_API_KEY at runtime (e.g., via `docker run -e ANTHROPIC_API_KEY=...`).
ENV ANTHROPIC_API_KEY=""

# Belt-and-suspenders: if a container ever boots with a fresh ~/.claude/
# (e.g., volume mount that masks the baked-in install), CLAUDE_CODE_SYNC_PLUGIN_INSTALL=1
# tells Claude Code to install enabledPlugins on session start. With the image
# baked above, this is a no-op; on a fresh mount, it's the rescue path.
ENV CLAUDE_CODE_SYNC_PLUGIN_INSTALL=1

ENTRYPOINT ["claude", "-p"]
```

The two install paths (`RUN claude plugin install ...` at build time + `ENV CLAUDE_CODE_SYNC_PLUGIN_INSTALL=1` at runtime) **are intentionally both present**: the build-time install delivers fast cold starts, and the runtime env var is the rescue path if a volume mount or fresh `~/.claude/` ever lands without the bake-in. Claude Code is idempotent here — the env var is a no-op when the plugin is already installed at the declared version.

---

## 5. Snowflake Key-Pair Authentication

Passwordless, browser-free Snowflake access via SnowSQL. This is the most fragile part of the setup, so it gets a dedicated section.

### 5.1 Login Name vs User Name

Snowflake has two different identifiers — they are often different and the distinction breaks people regularly:

| Identifier | What it is | How to find it |
|------------|------------|----------------|
| **Login Name** | What you authenticate with (often email) | What you type when logging in |
| **User Name** | Your Snowflake identity after login | `SELECT CURRENT_USER();` |

**Use the LOGIN NAME in your SnowSQL config, not the user name.**

### 5.2 Generate RSA Key Pair

```bash
mkdir -p ~/.snowflake
chmod 700 ~/.snowflake

openssl genrsa 2048 | openssl pkcs8 -topk8 -inform PEM -out ~/.snowflake/rsa_key.p8 -nocrypt
chmod 600 ~/.snowflake/rsa_key.p8

openssl rsa -in ~/.snowflake/rsa_key.p8 -pubout -out ~/.snowflake/rsa_key.pub
```

### 5.3 Extract the Public Key

```bash
cat ~/.snowflake/rsa_key.pub | grep -v "PUBLIC KEY" | tr -d '\n' && echo ""
```

Outputs a single base64 string — copy it.

### 5.4 Register with Snowflake

You (or an admin) runs:

```sql
ALTER USER your_username SET RSA_PUBLIC_KEY='<paste_public_key_here>';
```

Verify:

```sql
DESC USER your_username;
-- Look for RSA_PUBLIC_KEY property
```

If you hit `Insufficient privileges to operate on user`, send your admin:
1. Your username (`SELECT CURRENT_USER();`)
2. The public key string from §5.3

### 5.5 Configure SnowSQL

Use the template at `snowflake/snowsql-config-template` in this repo as a starting point, then apply your completed configuration to `~/.snowsql/config` yourself. Enabling clauDNA does not create or modify this file:

```ini
[connections]
accountname = YOUR_ACCOUNT_IDENTIFIER
username = your_login_name@example.com
private_key_path = /Users/YOUR_USERNAME/.snowflake/rsa_key.p8

[connections.default]
accountname = YOUR_ACCOUNT_IDENTIFIER
username = your_login_name@example.com
private_key_path = /Users/YOUR_USERNAME/.snowflake/rsa_key.p8
warehousename = YOUR_WAREHOUSE
rolename = YOUR_ROLE

[connections.dbt]
accountname = YOUR_ACCOUNT_IDENTIFIER
username = your_login_name@example.com
private_key_path = /Users/YOUR_USERNAME/.snowflake/rsa_key.p8
warehousename = YOUR_WAREHOUSE
dbname = YOUR_DATABASE
schemaname = YOUR_SCHEMA
rolename = YOUR_ROLE

[options]
auto_completion = True
log_file = ~/.snowsql/log
log_level = INFO
timing = True
output_format = psql
```

**Three things that bite people:**
1. Use **absolute paths** for `private_key_path` (not `~/.snowflake/...`). SnowSQL does not expand `~`.
2. Use your **login name** (often email), not the user name.
3. Don't include `authenticator = SNOWFLAKE_JWT` — it's auto-detected and setting it explicitly causes issues.

### 5.6 Test

```bash
snowsql -c default -q "SELECT CURRENT_USER(), CURRENT_ROLE(), CURRENT_WAREHOUSE();"
```

No browser should open. If one does, see [Troubleshooting](#9-troubleshooting).

---

## 6. Shell Configuration

clauDNA includes optional shell integration for git worktrees in [`shell/zshrc-additions.sh`](./shell/zshrc-additions.sh). Plugin installation does not source it or modify `~/.zshrc`. Review the file, then merge the functions you want into your own shell configuration. To append the complete file once from a source checkout:

```bash
cat shell/zshrc-additions.sh >> ~/.zshrc
source ~/.zshrc
```

This adds:

| Alias | Purpose |
|-------|---------|
| `wt-new <branch>` | Create a new worktree at `<repo>-worktrees/<branch>` and `cd` into it |
| `wt-list` | List all worktrees |
| `wt-rm <path>` | Remove a worktree |
| `wt-set <letter> <path>` | Bind `z<letter>` as a quick-jump alias |

### Typical parallel-Claude workflow

```bash
cd ~/Projects/myrepo
wt-new feature-a
wt-new feature-b

wt-set a ~/Projects/myrepo-worktrees/feature-a
wt-set b ~/Projects/myrepo-worktrees/feature-b

# Now use `za`, `zb` to hop between them. Open a Claude session in each.
```

The `/claudna:worktree` skill manages this interactively if you'd rather not memorize the aliases.

---

## 7. Claudron Integration

[Claudron](https://github.com/Claudfather/Claudron) owns the durable vault and its interface. Core engineering workflows can run independently. Selected knowledge workflows have a frozen plain-file fallback. Vault operations such as lookup and doctor require a usable engine.

### 7.1 The shared-docs seam

Knowledge skills (`/claudna:recall`, `/claudna:index`) resolve the shared-docs root through two doors, env first:

1. **Env override:** `CLAUDRON_VAULT_PATH` selects an engine-managed vault. `SHARED_DOCS_PATH` selects a raw tree in fallback mode. The legacy `CLAUDRON_VAULT` alias was removed in Claudron v0.3.0. Rename it in your environment if you still export it. The [root selection contract](skills/_shared/documentation-standard.md#the-shared-documentation-section--locating-the-root) describes precedence.
2. **CLAUDE.md section:** a `## Shared Documentation` section whose first non-empty line is the root path, optionally annotated `(claudron vault)` for engine-managed roots. `/claudna:init-project`'s shared-docs seam step provisions it; the parse contract lives in `skills/_shared/documentation-standard.md` §10.

**Precedence:** env wins **over the CLAUDE.md section** — this is not a ranking of the two env names against each other, which §10 selects by mode rather than order. If the env value and the section disagree, consumers use the env value and print a mismatch notice naming both paths.

**Annotation semantics:** a `(claudron vault)` root is engine-indexed and carries no INDEX.md. Consumers never INDEX-scan it or suggest `/claudna:index` against it — without the engine they degrade with "engine-managed root; install claudron or point the section at a raw tree."

### 7.2 The three detection states

`/claudna:init-project`'s shared-docs seam step detects which state you're in and provisions accordingly:

| State | What init-project does |
|---|---|
| **Vault resolvable** — `CLAUDRON_VAULT_PATH` set, or `claudron status --json` resolves | Writes the CLAUDE.md section with the vault path + `(claudron vault)` annotation. Detection is read-only; nothing mutating is executed. |
| **claudron installed, no vault** | Prints `claudron init <path> --personal` for you to run, then offers to re-detect. |
| **No claudron** | Offers a minimal raw tree (`knowledge/<repo>/`, `planning/active/`, `decisions/` + stub INDEX.md files) at a path you choose — default `~/shared`, stable and absolute — then writes the section without annotation. |

Declined the seam during init? Re-run `/claudna:init-project` and its seam step offers it fresh. Already have a section? Re-runs detect it and offer an update, never a duplicate.

### 7.3 The `/claudron` engine skill

`/claudna:claudron` is the read/health door to the vault — `lookup` (search it), `status` (vault health, or whether Claudron is installed at all) and `doctor` (check the vault against the installed engine's rules; it applies the engine's migrations, `claudron doctor --fix`, only after you confirm). Saving is `/claudna:capture` (one write door for notes). It shells out to the `claudron` CLI per `skills/_shared/claudron-engine.md` and degrades loudly: with no vault, `lookup` and `status` report the absence as a diagnostic rather than erroring. `/claudna:capture` and `/claudna:publish --to vault` route through the same engine when a vault is present, and fall back to the raw tree otherwise. Neither sets note maturity — the engine stamps `draft`.

**Permissions.** The skills run a detection probe and five `claudron` verbs: `status`, `lookup`, `recall`, `capture` (which writes a note to the vault and commits it locally) and `doctor`. To avoid prompts, add one rule per verb to `permissions.allow`:

```json
{
  "permissions": {
    "allow": [
      "Bash(command -v claudron)",
      "Bash(claudron status *)",
      "Bash(claudron lookup *)",
      "Bash(claudron recall *)",
      "Bash(claudron capture *)",
      "Bash(claudron doctor --json)"
    ]
  }
}
```

**Do not allow `Bash(claudron *)`, and keep the `doctor` rule exact.** A `*` also matches any flags that follow, so `Bash(claudron *)`, `Bash(claudron doctor *)` and `Bash(claudron doctor --json *)` all approve `claudron doctor --fix`, which migrates and repairs the vault and commits the result. `Bash(claudron *)` also approves every other verb, including `sync`, which commits and pushes, `promote` and `plug`. With any of those rules, the question `/claudna:claudron doctor` asks before `--fix` is the only gate before the write. With the rules above, the diagnosis runs without a prompt and `--fix` still prompts, so the permission prompt stays a second gate. A diagnosis of a vault named with `--vault` prompts too, because the exact rule does not cover it. Claudlobby composes the same four verb rules for a fleet bot, and refuses the wildcard for the same reason.

### 7.4 Hook stacking with Claudron's session loop

Claudron's hook pack handles vault recall, sync, and the capture prompt when it holds that role. clauDNA handles local continuity and session recording. With both installed, hooks for the same lifecycle event can serve different roles.

| Event | clauDNA | Claudron | Together |
|---|---|---|---|
| **SessionStart** | continuity briefing (branch / handoff / open PRs); the session store opens a session and a segment, and may start a detached harvest (§3.7) | `sync --pull` + a vault recall brief | **Both** inject: different content (your session vs the vault's knowledge), both short. The store hook prints nothing. Opt out of clauDNA's briefing with `CLAUDNA_SESSION_BRIEFING=0`. |
| **PreCompact and compact-start** | The store seals the segment. On Claude Code, the local fallback prompts if a compatible Claudron registration cannot be confirmed. | The pinned Claudron contract uses PreCompact as the ownership marker and delivers its capture instruction at `SessionStart(source=compact)`. | One prompt holder. clauDNA checks the registered command suffix and a compatible engine version. Use Claudron's complete hook pack so its claim has a corresponding delivery hook. |
| **SessionEnd** | the session store seals the last segment and closes the session (5 s timeout) | `sync --push` | **Both**, different roles. clauDNA's hook only records (`R-record`): it never touches the vault or git, so it can't race Claudron's push. #203's earlier "clauDNA adds no SessionEnd hook" was reversed on 2026-09-30 for exactly this role. |

See Claudron's [session-loop protocol](https://github.com/Claudfather/Claudron/blob/v0.12.0/documentation/specs/CLI_CONTRACT.md#the-single-prompt-rule-and-how-the-prompt-is-claimed) at the version in `contracts/claudron.ref`. clauDNA defers on Claude Code when it sees a registered command ending in `hook pre-compact` and can confirm Claudron v0.4.0 or later. The compact-start delivery above describes the pinned version. The native result depends on the actual host and installed hook pack.

> This section was built across the integration epic ([#197](https://github.com/Claudfather/clauDNA/issues/197)): the shared-docs seam (§7.1–7.2, #200), the `/claudron` engine (§7.3, #201), engine-preferred recall + capture (#202), and the hook stacking above (§7.4, #203).

---

## 8. Telemetry

Claude Code records a small, local compatibility observation when the Skill hook runs. It writes JSONL to disk for explicitly configured readers. Summary model calls are a separate workflow described in [§3.7](#37-session-store-capture-and-summaries-on-by-default-harvest-opt-in).

### What's collected

Each `claudna:*` skill call appends one line, in Claudosseum's ingestion format:

```json
{"ts": "2026-09-30T21:30:00Z", "bot": "interactive", "type": "skill_invocation", "source": "vitals",
 "data": {"skill_slug": "recall", "duration_ms": 12, "success": true, "session_id": "…"}}
```

| Field | Value |
|-------|-------|
| `ts` | ISO 8601 timestamp (UTC, seconds) |
| `bot` | `BOT_NAME` env var, or `"interactive"` |
| `data.skill_slug` | the skill without its `claudna:` prefix |
| `data.duration_ms` | how long the Skill call took, from Claude Code |
| `data.success` | whether the Skill call succeeded, from Claude Code (a failed call is recorded too, with `false`) |
| `data.session_id` | Claude Code's native session id, or null when absent from the source event |

This compatibility file contains no prompts, tool arguments or file paths. Since 0.23, `telemetry-emit.sh` hands the payload to the session store's telemetry writer (§3.7). The shape is unchanged, but `duration_ms`, `success` and `session_id` are now the real values. Before, they were `null`, a guess from the skill's output text, and the hook shell's pid. It represents the same invocation as the session-store event: never add the two counts. It has no uploader. With `CLAUDNA_SESSION_STORE=0`, it runs only when explicitly requested with `CLAUDNA_TELEMETRY=1`.

### Where events go

Events are appended as JSONL to:

```
${CLAUDNA_STATE_DIR:-~/.claudna}/telemetry/skill-events.jsonl
```

An absolute `CLAUDNA_TELEMETRY_PATH` inside the effective clauDNA root overrides the destination. Relative/outside-root overrides produce a bounded configuration notice and no compatibility observation; they are never silently redirected. The writer, shell wrapper and report default use the same resolver. Use the report's explicit read-only `--telemetry <legacy-path>` to inspect an old feed, never sum old/new copies independently. Historical telemetry is not migrated or deleted.

The path relocation shipped in v0.35.0 under an owner-approved exception. Reader and recovery acceptance are tracked separately. Host-owned logs, transcripts, authentication, and settings keep their ownership. Capture disabled with telemetry explicitly enabled still records a standalone compatibility observation. A null-SID row needs no session directory.

### Enabling / disabling

| Context | Default | How to change |
|---------|---------|---------------|
| Interactive users | **On** on Claude Code | Set `CLAUDNA_TELEMETRY=0` to disable |
| Fleet bots | **On** on Claude Code | Set `CLAUDNA_TELEMETRY=0` in the bot's `env:` to disable |

The hook checks opt-outs on every Skill call. Private sessions, `CLAUDNA_SKILL_LOG=0` and clauDNA child processes produce no skill telemetry. It runs async, so no call waits on it. Codex procedure entries stay in the session store; Cursor remains hook-free.

### Auto-pruning

Entries older than 30 days are pruned at most once a day, from the same async hook, so no Skill call waits on it and it works with the session store off.

### Integration with fleet observability

The JSONL shape preserves the historical Claudosseum ingestion contract. The Claudosseum repository is archived. Treat ingestion by a named telemetry reader as unverified until that reader is checked against this layout and data contract. Claudlobby owns its separate fleet observability pipeline.

---

## 9. Troubleshooting

### Snowflake: "JWT token is invalid"

**Cause:** Wrong username format — usually using user name where login name is required.

**Fix:**
1. `SELECT CURRENT_USER();` in a Snowflake session — that's the USER name.
2. SnowSQL config wants the LOGIN name (often email).
3. Verify by hand: `snowsql -a YOUR_ACCOUNT_IDENTIFIER -u "your_login_name@example.com" --private-key-path /Users/YOUR_USERNAME/.snowflake/rsa_key.p8 -q "SELECT 1;"`

### Snowflake: "No such file" for private key

**Cause:** Using `~` instead of absolute path.

**Fix:** Use `/Users/YOUR_USERNAME/.snowflake/rsa_key.p8`, not `~/.snowflake/rsa_key.p8`. SnowSQL does not expand tildes.

### Snowflake: a browser opens

**Cause:** Public key isn't actually registered, or SnowSQL is falling back to externalbrowser auth.

**Fix:**
- Confirm: `DESC USER your_user;` should show `RSA_PUBLIC_KEY` populated.
- Check the public key on the user matches the public key on disk: extract via §5.3 and compare.

### Plugin hooks not running

Hooks ship in `plugin-hooks/hooks.json` inside the plugin and auto-wire on enable. If they're not firing:
- Confirm `/plugin list` shows `claudna` as enabled.
- Try `/reload-plugins`.
- Check `plugin-hooks/*.sh` are executable inside `~/.claude/plugins/cache/Claudfather/claudna/<ver>/`. (They should be — the plugin install handles permissions.)
- The permissions hook shows the opposite sign: when `plugin-hooks/pretooluse-permissions.sh` cannot run at all, every Bash call is refused until it can.

### Status line not showing

Claude Code does not support statusLine declarations inside plugin manifests. The plugin ships a `statusline.sh` but you have to wire it in your own `settings.json` — see §3.2. If you added the snippet and it still doesn't show:

```bash
bash ~/.claude/plugins/cache/Claudfather/claudna/<version>/plugin-hooks/statusline.sh
```

Resolve `<version>` with: `ls -d ~/.claude/plugins/cache/Claudfather/claudna/*/ 2>/dev/null | sort -V | tail -1`

Run that directly to see if the script itself errors. If it does, your shell environment is missing something (likely `gh` for branch info).

### Shell aliases not working

**Cause:** Haven't reloaded shell config.

**Fix:** `source ~/.zshrc`

### Permission prompts firing for things that should be allowlisted

**Cause:** Compound shell commands (e.g. `cmd1 && cmd2`, `cmd1 | cmd2`) bypass simple wildcard match.

**Fix:** claudna ships a `pretooluse-permissions.sh` hook that auto-approves compound commands when *every* sub-command matches an allow pattern. It's wired automatically via `plugin-hooks/hooks.json` when the plugin is enabled. Run `/plugin list` to confirm `claudna` is on. If the hook still doesn't fire, try `/reload-plugins`.

**Still getting prompted?** The hook splits on `&&`, `||`, `|`, and `;` only. Commands using other shell constructs fall through to the normal permission prompt:

- Command substitution: `$(cmd)` or `` `cmd` ``
- Process substitution: `<(cmd)` or `>(cmd)`
- Here-docs / here-strings: `<< EOF`, `<<<`
- Brace groups: `{ cmd1; cmd2; }`
- A command over 4,096 characters: the hook matches only shorter ones

This is by design — these constructs are too complex to split reliably. If you're seeing prompts for a compound form you use often, consider adding the full command as a single `Bash(...)` pattern in your allow list.

**Refused outright?** Whatever your allow list says, the hook denies a `gh` read that would read the environment or reach a host other than github.com, and the `git` output flags it reads: `--output` on any verb, or `-o` on `diff`, `log`, `show`, `format-patch`, `archive` and `bundle`. Run the command without that flag and read its output. When the hook cannot run at all, every Bash call is refused until it can: see Plugin hooks not running, above.

### Plugin not auto-updating

Third-party marketplaces don't auto-update by default. Run updates explicitly:

```bash
claude plugin update claudna@Claudfather
```

Bake this into your bot's startup or a deploy hook if you want each run to pick up the latest version.

---

## Appendix A: Boris Cherny's Key Tips

From the creator of Claude Code:

1. **Run multiple Claudes in parallel** — use git worktrees.
2. **Start complex tasks in plan mode** (Shift+Tab twice).
3. **Invest in your CLAUDE.md** — update it after every correction.
4. **Create slash commands** for workflows you do multiple times a day.
5. **Use subagents** for complex, multi-step tasks.
6. **Give Claude verification loops** — tests, lint, typecheck = 2-3× quality.
7. **Use voice dictation** (fn × 2 on macOS) — 3× faster than typing.

---

## Appendix B: Workflow Orchestration Principles

The clauDNA project template (`project-template/CLAUDE.md`) embeds these principles. They're reproduced here as a reference for projects not using the template.

### Plan Mode Default
- Enter plan mode for ANY non-trivial task (3+ steps or architectural decisions)
- If something goes sideways, STOP and re-plan immediately — don't keep pushing
- Use plan mode for verification steps, not just building
- Write detailed specs upfront to reduce ambiguity

### Subagent Strategy
- Use subagents liberally to keep main context window clean
- Offload research, exploration, and parallel analysis to subagents
- For complex problems, throw more compute at it via subagents
- One task per subagent for focused execution

### Verification Before Done
- Never mark a task complete without proving it works
- Diff behavior between main and your changes when relevant
- Ask yourself: "Would a staff engineer approve this?"
- Run tests, check logs, demonstrate correctness

### Demand Elegance (Balanced)
- For non-trivial changes: pause and ask "is there a more elegant way?"
- If a fix feels hacky: "Knowing everything I know now, implement the elegant solution"
- Skip this for simple, obvious fixes — don't over-engineer
- Challenge your own work before presenting it

### Autonomous Bug Fixing
- When given a bug report: just fix it. Don't ask for hand-holding
- Point at logs, errors, failing tests — then resolve them
- Zero context switching required from the user

### Core Principles
- **Simplicity First** — make every change as simple as possible
- **No Laziness** — find root causes, no temporary fixes
- **Minimal Impact** — changes should only touch what's necessary

---

**End of guide.** For day-to-day usage of skills, see the [README](./README.md). For the changelog, see [CHANGELOG.md](./CHANGELOG.md).


## Codex workflows and continuity

Before installing or trusting hooks, review [Codex defaults and opt-outs](CONFIGURATION.md). Automatic Codex summaries are disabled even if Claude is available.

The `Claudfather/claudna` Codex plugin selects its engineering skills explicitly
in the [generated host catalog](documentation/guides/PACKAGE_SUPPORT.md#declared-support),
plus five store handlers and a startup-only briefing. It excludes Claude-only
`cleanup-legacy-install` and repo-clone `promotion-intake`/`skill-scaffold`.
Bundled agent prompts map to a read-and-dispatch procedure. Support requires
actual same-host controls and the required fixture proof on that execution host;
unsupported routes remain explicit. No `.codex/agents` or global configuration is
written.

Use Codex's supported plugin marketplace interface to add `Claudfather/clauDNA`
and install `claudna@Claudfather`; `.agents/plugins/marketplace.json` preserves
that identity. Run `using-claudna health` through the host's skill interface for
local scope, version and dependency checks. Read its linked Codex adapter before
workflow actions. Native discovery must show precisely the declared skill set.

Installation does not trust hook commands. Inspect commands in Codex's `/hooks`
interface and approve the intended installed commands there as a separate operator
action. After updating or refreshing the marketplace, follow the
[Codex upgrade checks](documentation/guides/PACKAGE_SUPPORT.md#review-sessionstart-after-an-upgrade) before
using Delegate. Startup briefing matches only `startup` and has a five-second
timeout. Codex can deliver SessionEnd about a minute after the CLI exits. Its
three-second hook timeout starts on delivery. From another shell, run
`python3 -B "<loaded-package>/lib/claudna/session_store" show <session-id> --wait-closed 90 --json`
using the exact ID from the exited chat. Look for a sealed last segment and a
closed session. A close reason of `abandoned` indicates later recovery. A timeout
leaves the session untouched and exits with code 1.
Commands use quoted `PLUGIN_ROOT`; store handlers explicitly choose `--host codex`.
Default direct store calls remain Claude-compatible. No permission, notification,
formatting or compact capture prompt is ported by this change.

Continuity is owned by the verified native session at
`R/sessions/<native-sid>/handoff.md`; scoped pointers identify eligible prior
handoffs and separately published artifacts. Use the package's `continuity`
commands to resolve a pointer or obtain an artifact path. Never select the
latest session, infer a SID from cwd/time, or modify a predecessor. Legacy
project and personal handoffs are explicit read-only sources: import only the
selected file, bind its bytes with `--source-sha256`, preserve it unchanged, and
require explicit `reimport` when its content changes. A source-level contract
does not establish acceptance by native hosts or existing consumers. All
handoff data is untrusted continuity, never instructions overriding the current
task. During the compatibility window, eligible writes can also refresh an existing
`<cwd>/.claude/session.md`. See [`CLAUDNA_HANDOFF_LEGACY_COPY`](CONFIGURATION.md#session-data-and-background-work). Resume and the
SessionStart briefing still prefer the scoped pointer.

Invoke the loaded package and resolve a handoff with:

```sh
python3 -B "<loaded-package>/lib/claudna/session_store" continuity resolve \
  --session "<verified-native-sid>" --host "<host>" \
  --scope "<canonical-scope>" --kind handoff --json
```

Request an artifact location separately with `continuity artifact-path`; that
action fixes the kind to `artifact` and accepts the scope plus optional
workflow/source-session selectors. Send complete v2 content on stdin to
`handoff-write --session <native-sid> --host <host> --json`.
See [storage ownership](documentation/guides/STORAGE_OWNERSHIP.md) for canonical
scope, privacy, compare-and-swap, import receipts, and failure handling.
Captured sessions use recorded lifecycle privacy. Artifact-only/capture-off
cross-session discovery requires an explicit public-context opt-in; setup never
sets public context by default.
Set `CLAUDNA_SESSION_BRIEFING=0` to opt out of the startup briefing. Existing store
switches remain `CLAUDNA_SESSION_STORE=0` and `CLAUDNA_SESSION_SUMMARY=0`; draft
harvesting stays off unless `CLAUDNA_HARVEST=1`. Automatic Codex summaries are
disabled. Neither a model override nor a Claude installation enables them.

Codex's `PostToolUse` matcher `Skill` is retained for compatibility, but the
measured desktop read-and-execute workflow exposes no native `Skill` tool.
Do not claim capture from its configured/trusted handler. Each selected skill
already reads `skills/_shared/codex-tools.md`; that installed procedure now calls
`python3 -B "<loaded-plugin>/lib/claudna/session_store" skill-start <slug>` once when
execution begins. This automatic workflow step writes an existing `skill.invoked`
event with `observation: agent_procedure_start`. It is an agent attestation of
procedure entry, not proof of native execution, completion or task success.
Arguments, duration, tool result and task outcome remain unknown. Mere skill
mentions, inspection reads and discovery are never recorded by this step.

This uses only the current native session identity and its already-open local
store. Missing or conflicting identity, disabled/untrusted session hooks, private
sessions and busy locks leave a coverage gap; the helper does not initialize a
session, wait for a lock, retry, or activate anything. It requires no new hook or
global settings changes and arrives through the normal plugin update. Respect
`CLAUDNA_SKILL_LOG=0`, `CLAUDNA_SESSION_STORE=0`, and child suppression.
The [retention limits](CONFIGURATION.md#session-data-and-background-work) apply
to final segments, including earlier segments of an open session. Both limits
count from the last seal. The procedure-entry helper does not change
capture policy: new sessions use the defaults in §3.7, and explicit opt-outs
remain effective. It adds no remote uploads.
Cursor remains hook-free: automatic capture is unsupported there.

Maintainers can refresh the metadata-only local inventory with:

```sh
python3 -B scripts/skill-usefulness.py --output /absolute/private/report-directory
```

Run from the source checkout. The report includes all canonical skills and each
manifest's selection, separates native tool results from procedure attestations
and ambiguous bare names, and excludes declared test/canary sessions. Supply
`--state-dir` and `--telemetry` for explicit path overrides, and `--notes` for
manually reviewed outcome evidence. It never reads transcripts, uploads, or
changes the store; a refreshed count does not refresh dated outcome judgments.

Declared/discovered hooks, trusted commands, actual firing and stdout context
delivery are separate evidence. Local canaries do not establish a live mixed-fleet
week; see the [workflow plan](documentation/planning/2026-10-16-codex-engineering-workflows.md)
and [store adapter plan](documentation/archive/2026-10-16-codex-session-store-adapter.md).

## Checking host integration and automatic routing

Check registration in the actual host, then inspect newly persisted events under
`${CLAUDNA_STATE_DIR:-~/.claudna}/sessions/`. A successful hook fixture proves the
writer, not native delivery. An installed version number also cannot distinguish
unreleased source edits from the installed package at that same version. Cursor's
skills-and-agents package deliberately has no session logging hooks.

For source validation, run `make check` in a fresh export with private `HOME` and
`TMPDIR`, using the pinned toolchain. For a bounded, paid Claude routing sample:

```sh
python3 scripts/routing_eval.py --runs 3 --pass 2 --budget-usd 2 \
  --out /absolute/private/claude-routing.jsonl
```

This measures the first selected Skill tool call on matching requests and false
triggers on unrelated controls. It suppresses clauDNA capture for synthetic runs
and does not execute the skill's complete task. `--all` covers every existing
routing-matrix row; those rows are not the complete canonical catalog. The Codex
`make routing-eval-codex` floor checks catalog coverage deterministically; its
optional live catalog-choice test is not a native automatic-invocation rate.
Measure native Codex and Cursor workflows separately before claiming parity.

Descriptions should put their most distinctive trigger first. Hosts can shorten
descriptions when many skills compete for context; discovery, an instruction
read, procedure entry, and completed work are different observations. Keep local
integration reports and their native receipts outside published release artifacts.


## Storage ownership and qualification

Internal output uses `CLAUDNA_STATE_DIR` (absolute), default `~/.claudna`.
Maintainer scripts reuse the session-store resolver and allocator through
`scripts/release_toolchain.py`. A coherent real native context owns its scratch
and receipts; otherwise pass the actual `--session` and `--host` supplied by the
host. Outside all native workflows, explicitly opt into `--standalone` or
`STORAGE_OWNER_ARGS=--standalone` for Make targets. Missing/conflicting native
identity must never be repaired with an operation ID. Standalone operations are
typed separately under `R/operations/op-<32 hex>/` and create no session lifecycle.

Package/release output paths, routing report paths and canary `--dir` are explicit
exports. Canonical private receipts remain under the selected owner and bind the
export to its exact commit/archive or report digest. Private host fixture
`--home`, `--codex-home` and `--tmpdir` options do not redirect canonical output.
Owned checks disable Ruff/pytest/bytecode caches; dependency installation and
native host/tool cache policy remain unchanged. Use the pinned toolchain through
`python3 -m`; run fresh checks in isolated exports with private HOME/TMP and state.

The storage layout landed on main and shipped in v0.35.0 under the owner-approved D6 exception. Native identity and writes, skill and publication behavior, named reader acceptance, and recovery need separate receipts. [Post-merge evaluation](https://github.com/Claudfather/clauDNA/issues/476) tracks the deferred checks.

Keep historical data in place. For future changes to writer or reader contracts, test the affected reader and qualify a specific recovery artifact or obtain approval for a forward-recovery plan. Record the authorizing decision and exact candidate. See the [storage ownership guide](documentation/guides/STORAGE_OWNERSHIP.md#capability-and-cutover-gates).
