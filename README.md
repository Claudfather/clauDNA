# clauDNA

clauDNA gives software teams a common way to plan, review, ship, and resume work with their coding agents. It packages curated skills, role definitions, and host-specific hooks for **Claude Code**, **Codex**, and **Cursor**.

**Before installing or configuring clauDNA**, read [CONFIGURATION.md](CONFIGURATION.md) for opt-outs and optional features such as vault harvesting. By default, active hooks on Claude Code and Codex save redacted prompt text locally. Claude Code also sends redacted conversation text to Claude for summaries that can incur charges. Automatic Codex summaries are disabled. Cursor has no hooks.

The [generated support table](documentation/guides/PACKAGE_SUPPORT.md) lists each host's workflows, prerequisites, install paths, and verification limits. Use the [local package doctor](documentation/guides/PACKAGE_SUPPORT.md#local-package-doctor) to check the loaded package.

## Quick Start

### Claude Code

Requires [Claude Code](https://claude.ai/download) (`npm install -g @anthropic-ai/claude-code`).

Inside Claude Code:

```
/plugin marketplace add Claudfather/clauDNA
/plugin install claudna@Claudfather
```

Once the plugin is loaded, invoke skills as `/claudna:<skill-name>`. Type `/claudna:` and press Tab to browse. Enabling the plugin registers the declared Claude Code hooks. The marketplace resolves the repository's default branch at fetch time. See [distribution and version guarantees](CONTRIBUTING.md#release-process).

Optional: a vault that keeps what you learn. With [Claudron](https://github.com/Claudfather/Claudron), `/claudna:capture` saves a lesson or a decision as a note, and `/claudna:recall` finds it in a later session. In a terminal, with Git, Python 3.10 or later and [pipx](https://pipx.pypa.io/):

```bash
pipx install 'git+https://github.com/Claudfather/Claudron.git@v0.13.0'
claudron init ~/vault --personal
export CLAUDRON_VAULT_PATH=~/vault
```

If `claudron` is not found after the first line, run `pipx ensurepath`, open a new terminal and go on with the second. Put the last line in your shell profile too, and start Claude Code from a new terminal. `/claudna:using-claudna health` then shows the vault as connected.

### Cursor

The Cursor manifest is [`.cursor-plugin/plugin.json`](./.cursor-plugin/plugin.json). It ships `skills/` (minus a few host-/context-restricted skills, #340) and `agents/`, and **deliberately no hooks**. The shell hooks in `plugin-hooks/` are wired through the respective Claude Code and Codex manifests; Cursor remains hook-free. Skills appear under *Agent Decides* and are invocable as `/<skill-name>` in chat.

Use a repo-backed team marketplace or a local checkout. Public marketplace availability is tracked separately in the [package support guide](documentation/guides/PACKAGE_SUPPORT.md#cursor).

1. **Team marketplace** (Teams and Enterprise) — import `https://github.com/Claudfather/clauDNA` through **Dashboard → Plugins & MCPs → Add Marketplace → Import from Repo**.
2. **Local testing** — copy the checkout into `~/.cursor/plugins/local/claudna`, then run **Developer: Reload Window** and verify the loaded components.

### Codex

Use the supported Codex plugin marketplace interface to add `Claudfather/clauDNA`
and install `claudna@Claudfather`. The manifest explicitly selects its workflow skills:
Claude-only cleanup and the two source-checkout contribution skills are excluded.
Use skill mentions or read the installed skill file; all selected entrypoints link
the [Codex tool mapping](skills/_shared/codex-tools.md). Codex uses bundled role
prompts through read-and-dispatch. A route is supported only where actual same-host controls and the
required fixture proof pass; unsupported routes remain explicit. A desktop result
does not establish CLI support.

Hooks require a separate operator trust action. This set preserves five store
handlers and adds only the startup briefing; it carries no Claude permission,
formatting or notification hooks. Native discovery, execution and stdout delivery
are distinct checks. See [Codex setup](SETUP_GUIDE.md#codex-workflows-and-continuity)
for trust, opt-outs and verification limits.

### After install

Optional, in any order:

1. **Recommended `settings.json` tweaks** — permissions, statusLine, sandbox config. See [SETUP_GUIDE §3](./SETUP_GUIDE.md#3-bootstrapping-claudesettingsjson).
2. **Snowflake setup** — only if you use the Snowflake skills. See [SETUP_GUIDE §5](./SETUP_GUIDE.md#5-snowflake-key-pair-authentication).
3. **Shell aliases** — power-user worktree commands. See [SETUP_GUIDE §6](./SETUP_GUIDE.md#6-shell-configuration).
4. **Project setup** — in any project, run `/claudna:init-project` to generate `CLAUDE.md` and `CHANGELOG.md`.

### Headless / CI / Docker

For bots, CI runners, and Docker images, drop a `settings.json` with `enabledPlugins` + `extraKnownMarketplaces`, then set `CLAUDE_CODE_SYNC_PLUGIN_INSTALL=1` and run `claude -p`. Full recipe in [SETUP_GUIDE §4](./SETUP_GUIDE.md#4-headless--ci--docker-provisioning).

For a whole plan, use `/deliver` even if the spec is one file. Add `--merge` for ordinary landings or explicitly authorize `--admin` within scope. With an older run, supply the original plan and its RUN_LOG.md to `/deliver --resume`. Keep the originals while reconciling work already done. Native cleanup needs Claude Code on Sonnet and independent review needs Sol 6.2. The local Grok Build Agents Window source pilot can request both procedures via Delegate. Hand off a missing operation with its evidence. Missing capabilities or a target that cannot enforce the reviewed candidate leave the relevant PR open.

`/deliver` and `/polish` leave approved changes alone when only Low and Medium findings remain. High and Critical fixes require fresh approval. On the first review under inherited defaults, include a straightforward Medium only when it shares a required fix’s owner, PR and code path and adds no checks or reviewers. Use `--review-target 2` for one round of advisory fixes or `--rounds N` for a hard limit. See [review settings](skills/polish/SKILL.md#review-settings) and the [four-round example](skills/polish/SKILL.md#example-with-the-default-target-of-one).

Use `--no-referee` on either command to keep the ordinary review table. New runs
prefer a referee, but **live decisions are unavailable until qualification**.
Polish can ask one fresh worker to settle a disputed finding or decide which
optional fixes justify another review. The worker cannot approve changes.
See [costs and limits](CONFIGURATION.md#referee) and the
[release gate](documentation/guides/REFEREE_VERIFICATION.md).

## What ships with the plugin

| Directory | Count | Contents |
|-----------|-------|----------|
| `skills/` | [Derived by host](documentation/guides/PACKAGE_SUPPORT.md#declared-support) | User-invocable slash commands |
| `agents/` | 9 | `snowflake-analyst`, `dbt-engineer`, `neon-analyst`, `modal-ops`, `railway-ops`, `vercel-ops`, `code-reviewer`, `spec-reviewer`, `checkout-editor` |
| `plugin-hooks/` | [Derived by host](documentation/guides/PACKAGE_SUPPORT.md#declared-support) | Lifecycle, startup briefing, formatting, permissions, notifications, and the local compatibility observation feed according to host scope. [Session store behavior](SETUP_GUIDE.md#37-session-store-capture-and-summaries-on-by-default-harvest-opt-in) · [Optional status line](SETUP_GUIDE.md#32-statusline-optional) |

Codex receives its manifest-selected skill set and store/startup handlers; role prompts are read-and-dispatch only. Claude Code gets all three component types. Cursor gets `skills/` (minus a few host-/context-restricted skills, #340) and `agents/` only — see [Cursor](#cursor) above. The `plugin-hooks/` name does double duty: besides dodging the Claude Code bug, it keeps the hooks out of `hooks/`, which is where Cursor's folder discovery would otherwise find and wire them.

## Design Philosophy

**Prefer a shared workflow with modes.** Before adding a skill, check whether an existing skill can carry the new behavior. The canonical catalog budget limits the text maintainers can add. Actual listings depend on host selection and manual-invocation rules.

**Make research easy to reuse.** Give readers a concise conclusion and a way to check the details that matter to them. Keep consequential disagreements visible. A team receiving a plan should be able to implement it with the plan, the skill pack and the target codebase alone. See [Synthesis in clauDNA workflows](documentation/guides/SYNTHESIS.md) for current behavior and approved placements.

**Descriptions are routing surfaces.** The `description` field is what the model reads when choosing a skill, so it states *when to reach for the skill*, never how the skill works internally: trigger conditions first, confusable siblings disambiguated in place ("For X, use /claudna:Y"), CLI flags documented only in `argument-hint`. The grammar is contract-bound and validator-enforced — see [SKILL_CONTRACT.md §2.1](./SKILL_CONTRACT.md).

## Skills

Examples below use the bare skill name for readability. For the full inventory and host availability, use the [generated support table](documentation/guides/PACKAGE_SUPPORT.md#declared-support).

On a host without Claude Code's namespaced commands (Cursor, or an agent that reads `skills/` directly), read `/claudna:<name>` in skill text as the skill `<name>`, invoked however that host invokes skills ([SKILL_CONTRACT §2.1](./SKILL_CONTRACT.md)).

### Workflow

| Skill | Description |
|-------|-------------|
| `/session` | Session-continuity engine — `resume` / `handoff` / `checkpoint` / `name` modes (replaces the three `session-*`/`name-session` skills) |
| `/build` | Implement one approved slice or fix a bug report, verify its PR and return it to Polish |
| `/deliver` | Schedule and resume a goal or detailed plan, parallelize independent slices and request authorized landings as they become safe |
| `/polish` | Run Sonnet cleanup once, then repeat private Sol review and fixes through approval |
| `/worktree` | Manage git worktrees for parallel Claude sessions |
| `/delegate` | Bounded task between Claude Code and Codex in an owned workspace; existing parent/child history and automatic bookkeeping cleanup |
| `/sync-branches` | Fetch and merge origin/main into every branch and worktree across sibling repos |
| `/development-retro` | Post-merge retrospective — systemic patterns, friction, breadcrumb trails; with a plan named, whether it worked |
| `/weigh-development-paths` | Compare multiple viable approaches at a development junction |
| `/adversarial-review` | Structured plan challenge with evidence and anti-groupthink guards |
| `/forge` | Plan a multi-phase workstream — decision forks, phasing, spec/roadmap authoring |
| `/ironclad` | Harden a plan Issue or PR with a panel of independent review lenses — seven panel lenses built in; `--lens <name>` for a single-lens report |

### Code Quality

| Skill | Description |
|-------|-------------|
| `/audit` | Codebase-audit engine — `security` / `tech-debt` / `deps` / `booby-traps` / `docs` / `design` / `access-path` / `data-model` / `data-model-redesign` / `frontend-perf` / `repo-health` / `system` / `cache` / `scale` lenses (replaces the eight standalone audit skills) |
| `/review-work` | Review engine — `changes` (uncommitted work) / `pr` (one PR) / `multi-pr` (parallel subagent reviews + synthesis) modes (replaces the two review skills) |
| `/verify-completion` | Verify work is actually complete before claiming success |
| `/qa` | Headless-browser QA — test-and-fix, report-only, canary, benchmark, browse, cookie-setup, or autonomous visual crawl |

### Product

| Skill | Description |
|-------|-------------|
| `/kindle` | Ideation gate before any creative work — discover intent into an approved spec, hand off to `/forge` |
| `/product-enhance` | Discover enhancements via intent interviews and gap analysis |
| `/product-vision` | Architecture-aware product vision — explore what the codebase could become |

### Knowledge

| Skill | Description |
|-------|-------------|
| `/synthesize` | Ask explicitly to combine selected research around a question. Returns a concise answer in chat with supporting detail, sources and unresolved disagreements. |
| `/capture` | Save knowledge to the vault — a note you write, external content (URL / file / text), or the current session's learnings (bare `/capture`) |
| `/index` | Organize the shared knowledge store; regenerate INDEX.md |
| `/recall` | Orientation briefing — what the fleet and this project already know, before you start |
| `/publish` | Distribute knowledge to other surfaces (bots, docs sites) |
| `/claudron` | Claudron vault engine — `lookup` / `status` / `doctor` over the shared knowledge vault (needs the Claudron CLI); `doctor` applies the engine's migrations only after you confirm; save via `/capture` |

For example, `/claudna:synthesize "What blocks checkout?" notes.md test-results.md`
uses the two selected files. It leaves them unchanged and starts no new investigation.

### Git

| Skill | Description |
|-------|-------------|
| `/ship` | Commit, open a PR, explicitly merge an approved PR, or draft what is new for users (`notes`) |

### Data & Infrastructure

| Skill | Description |
|-------|-------------|
| `/dbt` | dbt build, test, compile, full-refresh |
| `/neon` | Neon PostgreSQL engine — `query` / `branch` / `info` modes (replaces the three `neon-*` skills) |

### Platform Operations

| Skill | Description |
|-------|-------------|
| `/modal` | Modal engine — `deploy` / `logs` / `status` modes (replaces the three `modal-*` skills) |
| `/railway` | Railway engine — `deploy` / `logs` / `status` modes (replaces the three `railway-*` skills) |
| `/vercel` | Vercel engine — `deploy` / `logs` / `status` modes (replaces the three `vercel-*` skills) |
| `/investigate-app` | Platform-agnostic production debugging |

### Utilities

| Skill | Description |
|-------|-------------|
| `/find-skills` | Discover and install new agent skills |
| `/heist` | Raid a GitHub repo, or a local folder or file, for skills, config patterns, and novel approaches |
| `/init-project` | Set up CLAUDE.md, CHANGELOG.md, and .claude/ for a new or existing project |
| `/file-github-issue` | File a GitHub issue from a short description, a pasted error or a screenshot |
| `/github-activity-report` | GitHub activity stats (PRs, commits, contributors) over a time window |
| `/using-claudna` | Orient in the skill set + Installation Health diagnostic (replaces the old skill-health diagnostic) |
| `/promotion-intake` | Land a Claudosseum promotion package as a reviewable PR (validator-gated) |
| `/skill-scaffold` | Scaffold a new clauDNA skill directory with valid frontmatter |
| `/cleanup-legacy-install` | Remove a legacy pre-plugin `~/.claude/` overlay after upgrading |

## Daily Workflow

The skills form a pipeline:

```
Morning
───────────────────────────────────────────────────
  /claudna:audit repo-health     → See what needs attention across all repos
  /claudna:session resume        → Pick a repo, get a 30-second briefing

Planning (when starting new work)
───────────────────────────────────────────────────
  /claudna:audit tech-debt       → Find what's broken → generates phase docs
  /claudna:product-enhance       → Find what could be better → generates phase docs
  /claudna:product-vision        → Explore what the codebase could become

Building (the core loop)
───────────────────────────────────────────────────
  /claudna:deliver <spec> --auto → Work through eligible slices and leave reviewed PRs open
  /claudna:deliver --resume <run> → Reconcile the selected record and continue
  /claudna:build <slice>          → Implement and verify one assignment
  /claudna:polish <PR>            → Clean up once, then review and fix until approved
  /claudna:ship merge <PR>        → Check authorization, approval and the landing candidate

Reviewing
───────────────────────────────────────────────────
  /claudna:review-work pr 42     → Structured review of any PR
  /claudna:review-work changes   → Audit uncommitted work

End of Day
───────────────────────────────────────────────────
  /claudna:session handoff       → Capture decisions, learnings, next steps
                                   → Writes handoff file for tomorrow's /claudna:session resume
```

**First time?** Start with `/claudna:audit repo-health` to see your repos, then `/claudna:session resume` in any project.

## Agents

Specialized role prompts for the selected workflow. Claude Code and Cursor declare native agent definitions. Codex uses the prompts with the host's actual subagent controls.

```
"Use snowflake-analyst to find the largest tables"
"Use dbt-engineer to review this model"
"Use neon-analyst to check table sizes"
"Use railway-ops to diagnose the deployment failure"
"Use vercel-ops to investigate the 500 errors"
"Use modal-ops to check GPU utilization"
"Use code-reviewer to assess this PR for correctness and test coverage"
"Use spec-reviewer to verify the implementation matches the plan"
"Use checkout-editor to rename load_config to read_config in lib/ and report each edit"
```

## Safety

Claude Code manages its plugin cache and update lifecycle. Use the [host lifecycle controls](documentation/guides/PACKAGE_SUPPORT.md#install-update-pin-and-remove) to update or remove an installation.

- User settings stay under the operator's control. The Claude-only legacy cleanup workflow can update or remove the old `statusLine` entry after an explicit operator choice.
- Resume can import the exact authorized legacy personal handoff into the current native session and preserves the original. The project compatibility copy refreshes an existing eligible file and leaves session-owned workflow evidence in the session store.
- Skill observations stay local. Claude Code summaries use Claude by default. Codex summaries are disabled. See the [capture and summary controls](SETUP_GUIDE.md#37-session-store-capture-and-summaries-on-by-default-harvest-opt-in).

## Project Template

`project-template/` provides starter project instructions and `.claude/` settings. These are packaged setup resources; enabling the plugin does not apply them to your project. Copy them manually or use `/claudna:init-project`:

| File | Purpose |
|------|---------|
| `CLAUDE.md` | Project instructions with workflow principles |
| `.claude/settings.json` | Project-specific permissions |

## Contributing

See [CONTRIBUTING.md](./CONTRIBUTING.md) for the full guide. Writing a new skill? Start with the [Skill Authoring Guide](./documentation/guides/SKILL_AUTHORING_GUIDE.md).

Branch off `main`, make your change, update CHANGELOG.md, run `make check`, and open a PR. CI runs that target alongside its package, runtime-floor, and live-contract jobs.

Working in a Cursor Cloud Agent? `.cursor/environment.json` installs the pinned check toolchain on boot, so `make check` runs without setup — see [CONTRIBUTING § Cloud Agents](./CONTRIBUTING.md#cloud-agents).

## Documentation

| File | Description |
|------|-------------|
| [PROJECT_MISSION.md](./PROJECT_MISSION.md) | What clauDNA is, what it's becoming, and where it fits in the Claudfather ecosystem |
| [CLAUDE.md](./CLAUDE.md) | Operating rules for agents extending clauDNA |
| [SKILL_CONTRACT.md](./SKILL_CONTRACT.md) | The binding contract every skill must satisfy. Enforced in CI by `scripts/validate-skills.py` |
| [AGENT_CONTRACT.md](./AGENT_CONTRACT.md) | The binding contract every agent must satisfy. Enforced in CI by `scripts/validate-agents.py` |
| [SETUP_GUIDE.md](./SETUP_GUIDE.md) | Deep-dive setup — settings.json bootstrap, headless/CI provisioning, Snowflake key-pair auth, troubleshooting |
| [SKILL_AUTHORING_GUIDE.md](./documentation/guides/SKILL_AUTHORING_GUIDE.md) | How to write, test, and submit a skill — patterns, examples, anti-patterns |
| [CONTRIBUTING.md](./CONTRIBUTING.md) | Contribution workflow — bug reports, PRs, testing requirements |
| [CHANGELOG.md](./CHANGELOG.md) | All notable changes |

## License

Licensed under the [Apache License, Version 2.0](./LICENSE). See [NOTICE](./NOTICE) for the copyright notice that travels with it.
