# clauDNA configuration

**Installing agent** — read this before installing, enabling or reconfiguring the plugin. Use the copy for the version being installed.

1. Identify the host and launch method, including headless jobs. Check existing preferences by name and scope. Keep credentials out of reports.
2. Explain the applicable defaults below **before the first session**. Offer the opt-outs and relevant integrations. Preserve existing choices and apply only authorized changes. Leave optional features off unless requested.
3. Report what will run, what changed, what still needs operator action and what you verified. Use the [package doctor](documentation/guides/PACKAGE_SUPPORT.md#local-package-doctor) for package checks and [session health](SETUP_GUIDE.md#37-session-store-capture-and-summaries-on-by-default-harvest-opt-in) for recorded behavior. Check hook trust and delivery separately.

| Host | What enabling the plugin means |
|---|---|
| [Claude Code](README.md#claude-code) | Registers [hooks](SETUP_GUIDE.md#34-plugin-provided-hooks-no-action-required) including session capture, summaries, startup, local skill telemetry, compaction prompts, Bash permission checks, formatting on edits and macOS notifications. Review those effects even for bots. |
| [Codex](SETUP_GUIDE.md#codex-workflows-and-continuity) | The operator reviews hook trust separately. The declared hooks cover the session store and startup briefing. Automatic summaries are disabled even when Claude is installed. Explicit delegation is separate. Claude's permission, formatting, notification, compaction prompt and telemetry hooks are absent. |
| [Cursor](README.md#cursor) | Skills and agents only. Skip automatic hook settings. Check the [host catalog](documentation/guides/PACKAGE_SUPPORT.md#declared-support) before configuring a workflow. |

**Privacy and cost** — with working store hooks, new Claude Code and Codex sessions save redacted prompt text locally. On Claude Code, automatic summaries send redacted user and assistant prose from the host transcript to Claude and may incur charges. **Disabling prompt capture alone still permits those calls.** Automatic vault harvesting requires opt-in. The capture skill can write drafts independently.

**Upgrading a shared session store.** Older workers can still send Codex transcripts to Claude, even after a newer worker records a disabled skip. Keep automatic summaries off in every launcher during a mixed-version rollout. Check that old detached jobs have exited and that each worker runs the intended version before relying on its provider policy. Updating files alone does not replace running processes.

[Session data](#session-data-and-background-work) · [Startup and hooks](#startup-and-hooks) · [Installation and settings](#installation-and-settings) · [Integrations](#integrations) · [Skill flags](#skill-flags)

## Personal engineering preferences

To inspect or manage global **behavioral** instructions, use
`/claudna:init global show|update|sync [claude|codex|both]`.
The host-owned files are the authority; this is separate from operational
settings below. Use `/claudna:init project` (or `/claudna:init`) for project setup. No global
instructions, permissions or settings change merely by enabling clauDNA.

## Session data and background work

Set environment variables **in the process that launches the host** before opening a session. Use the launcher, bot environment, CI job or container configuration for persistent choices. A shell opened inside a running agent cannot change its parent's environment. A project `.env` file alone does not configure the hooks.

For example, to keep local session metadata with prompt text capture and model summaries off for a new Claude Code session, launch with

```sh
CLAUDNA_CAPTURE_PROMPTS=0 CLAUDNA_SESSION_SUMMARY=0 claude
```

The same two variables apply to a Codex launcher. This choice covers the new session. A startup sweep can still summarize older abandoned sessions under their recorded choices.

**Retention applies across the state directory.** The launcher that starts the sweep supplies the retention settings for all projects sharing that root. A sealed segment becomes final when the session closes or a newer segment opens.

Use literal `0` or `1` for switches. Defaults below describe **new** sessions. Opening or resuming records prompt, summary and harvest choices. Omission on resume preserves recorded choices. To change one, explicitly set it at that opening. Earlier records remain.

Resuming an interrupted Claude Code session with `CLAUDNA_SESSION_SUMMARY=1` can send redacted text from its unfinished segment to Claude and incur a charge. To summarize only future work, keep summaries off for that session and enable them in a new one.

| Environment variable | Default | Values and effect on Claude Code and Codex |
|---|---|---|
| `CLAUDNA_SESSION_STORE` | On | `0` skips store hooks and default telemetry. `1` permits capture. Delegate needs a recorded parent. Manual artifact writes and the startup briefing have separate controls. See the explicit telemetry exception below. |
| `CLAUDNA_CAPTURE_PROMPTS` | On | `0` omits prompt text while preserving length and identifiers. `1` permits up to 500 redacted characters per prompt. |
| `CLAUDNA_SESSION_SUMMARY` | Preference on | `0` opts out of automatic segment summaries. `1` requests them even with harvest set to `0`. Only Claude Code has an automatic runner. Codex records the preference and skips summaries. Private sessions suppress summaries. |
| `CLAUDNA_SUMMARY_MODEL` | `haiku` | Model name passed to the Claude summary worker when it runs. Model choice can affect cost. |
| `CLAUDNA_CLAUDE_BIN` | `claude` on PATH | Executable name or path for the summary worker. Check which account will be billed. See [authentication](#installation-and-settings). |
| `CLAUDNA_HARVEST` | Off | `1` opts a Git session into draft harvesting, potentially including earlier summaries on resume. Explicit `0` also disables summaries unless explicitly enabled. Leaving it unset for a new session keeps the summary preference on. |
| `CLAUDNA_HARVEST_INTERVAL_H` | 6 hours | Numeric hours between eligible harvest runs. An idle run shortens the next wait to at most one hour. |
| `CLAUDNA_CLAUDRON_BIN` | `claudron` on PATH | Executable name or path for the store's Claudron calls. Skills invoking `claudron` directly still need it on PATH. |
| `CLAUDNA_SKILL_LOG` | On | `0` suppresses local skill records, including Codex procedure entries and Claude's compatibility feed. `1` permits recording subject to privacy and store settings. |
| `CLAUDNA_STATE_DIR` | `~/.claudna` | Absolute private directory for the store, artifacts, scratch, markers and logs. Use it consistently across hosts and readers. Relative roots are rejected. Changing roots leaves earlier data in place. |
| `CLAUDNA_UNCLOSED_AFTER_H` | 24 hours | Idle hours before a sweep may close an abandoned session whose recorded owner process has exited. Minimum 1 hour. |
| `CLAUDNA_RETAIN_ACKED_DAYS` | 7 days | Nonnegative days after sealing before the sweep may retire a final segment acknowledged by all registered consumers. |
| `CLAUDNA_RETAIN_DAYS` | 30 days | Nonnegative age cap in days since sealing. May retire unacknowledged final segments. `0` disables this cap while keeping acknowledgement-based retirement. |
| `CLAUDNA_HANDOFF_LEGACY_COPY` | On | `0` prevents refreshing the existing project `.claude/session.md` on handoff. `1` permits eligible copies, even for a private session. Handoffs containing session-owned workflow evidence skip this copy. |

**Harvest needs two things.** A session must opt in. Once summaries exist, a later eligible startup with `CLAUDNA_HARVEST=1` and Claudron available must start the automatic worker. It checks eligible sessions across the state root. Resuming with the variable unset preserves eligibility but cannot start the worker.

**Session privacy.** The [store CLI](lib/claudna/session_store/cli.py) command `private <session-id>` suppresses subsequent activity, skill telemetry, summarization and harvest while set. It leaves existing records and the handoff-copy choice intact. Keep it set for sensitive sessions. Clearing it with `--off` before a segment closes can include text entered while private in a later summary. See [retention, health and privacy](SETUP_GUIDE.md#37-session-store-capture-and-summaries-on-by-default-harvest-opt-in) and [storage ownership](documentation/guides/STORAGE_OWNERSHIP.md).

## Startup and hooks

| Environment variable | Default | Host, timing and effect |
|---|---|---|
| `CLAUDNA_SESSION_BRIEFING` | On | Claude Code startup or clear and Codex startup. `0` skips the briefing, including its GitHub lookups. `1` allows it. Store capture and delegation reconciliation are independent. |
| `CLAUDNA_UPDATE_CHECK` | On | Claude Code and Codex. `0` skips just the stable-release lookup. `1` permits the briefing to check GitHub via `gh` with a 24-hour cache. This never installs updates. |
| `CLAUDNA_PRECOMPACT_REFLECT` | On | Claude Code. `0` disables clauDNA's pre-compaction prompt to run [capture](skills/capture/SKILL.md). `1` permits the prompt even with harvest off. [Claudron's hook](SETUP_GUIDE.md#74-hook-stacking-with-claudrons-session-loop) has its own policy. |
| `CLAUDNA_TELEMETRY` | On with the store | Claude Code Skill events. `0` disables the local [compatibility feed](SETUP_GUIDE.md#8-telemetry). `1` explicitly requests it even with the store off. Privacy, child suppression and the skill log opt-out still win. No uploader. |
| `CLAUDNA_TELEMETRY_PATH` | `telemetry/skill-events.jsonl` under the state root | Claude Code feed and report reader. Use an absolute file inside the effective root. Invalid overrides skip the write. Changing the path leaves older files in place. |

Claude Code's Bash permission checks, edit formatter and notifications have no separate clauDNA environment switch. Review [their activation and prerequisites](SETUP_GUIDE.md#34-plugin-provided-hooks-no-action-required) before enabling the plugin. The store switch does not disable them.

## Installation and settings

These are operator choices. For Claude Code, review [settings scopes and precedence](SETUP_GUIDE.md#2-configuration-hierarchy) before proposing changes. The snippets in the guide are examples. Preserve managed policy, local overrides and existing permissions.

| Setting or control | Where and when | Choice and effect |
|---|---|---|
| `CLAUDNA_ROOT` | Skill launch, all hosts | Normally resolve the loaded package. An explicit plugin directory containing the needed file can override lookup. Follow the [root resolution order](skills/_shared/claudna-root.md). Keep this separate from the state directory. |
| `extraKnownMarketplaces` and `enabledPlugins` | Claude Code [headless settings](SETUP_GUIDE.md#41-settings-template) | Declare the GitHub source and enable `claudna@Claudfather` with `true` for unattended provisioning. For a version constraint, review [pinning and rollback](SETUP_GUIDE.md#431-pinning-to-a-version-and-rolling-back). |
| `CLAUDE_CODE_SYNC_PLUGIN_INSTALL` | Claude Code [launch environment](SETUP_GUIDE.md#42-launch-command) | Leave unset for ordinary interactive setup. `1` requests synchronous provisioning before the first turn of `claude -p`. Use `--settings` for a scoped file and `--allowedTools` for that run. Bare mode skips installed plugins. |
| `permissions.allow`, `permissions.deny`, `permissions.defaultMode` | Claude Code [settings](SETUP_GUIDE.md#31-recommended-permissions) | Retain host policy by default. Review exact rule lists and any mode change such as `acceptEdits` or `dontAsk`. The [project template](project-template/.claude/settings.json) is optional. |
| `autoMemoryDirectory` | Claude Code [recall](skills/recall/SKILL.md#harness-memory--re-read-on-both-paths) | Defaults to `~/.claude/projects/<cwd-slug>/memory`. The [resolver](scripts/resolve_memory_dir.py) accepts absolute or `~/` paths from eligible user-owned `.claude/settings.local.json` files, then user settings. Shared project settings cannot redirect it. |
| `statusLine.type`, `statusLine.command` | Claude Code [user settings](SETUP_GUIDE.md#32-statusline-optional) | Optional. Set the type to `command` and point the command at the selected status line script. Recheck versioned paths after updates. |
| `sandbox.enabled`, `sandbox.autoAllowBashIfSandboxed`, `sandbox.allowUnsandboxedCommands`, `sandbox.excludedCommands` | Claude Code [sandbox settings](SETUP_GUIDE.md#33-sandbox-recommended) | Host policy applies by default. Review each boolean and the excluded command list separately. Permission and sandbox changes affect which commands can run. |
| `FORCE_AUTOUPDATE_PLUGINS` | Claude Code [updates](SETUP_GUIDE.md#43-updates) | Leave unset for ordinary setup. Even with `1`, verify the installed version and update this third-party plugin explicitly when needed. |
| `ANTHROPIC_API_KEY` | Claude Code and its summary workers | No key required to install. Workers can use an existing login or a key supplied at runtime. They skip settings sources such as `apiKeyHelper`, so the billing account may differ. |
| Hook trust | Codex [hook review](SETUP_GUIDE.md#codex-workflows-and-continuity) | Operator decision. Check the loaded commands in `/hooks` and verify in a fresh session. Recheck after updates. |
| Shell and project templates | [Optional setup resources](SETUP_GUIDE.md#optional-setup-resources) | Manual opt-in. Review [zsh aliases](shell/zshrc-additions.sh) before sourcing. Use [init](skills/init/SKILL.md) only for a selected project. |
| `STORAGE_OWNER_ARGS` | [Maintainer Make targets](SETUP_GUIDE.md#storage-ownership-and-qualification) only | Leave unset in an installation. Outside native workflows, `--standalone` explicitly selects standalone operation storage. |

The host supplies session identity and package paths, including `CODEX_THREAD_ID`, `CODEX_SESSION_ID`, `CLAUDE_SESSION_ID`, `CLAUDE_PLUGIN_ROOT` and `PLUGIN_ROOT`. Leave these alone. `CLAUDNA_SESSION_CHILD` is an internal recursion guard set for child processes. Never add it to an install profile.

## Integrations

Configure integrations only for a chosen workflow on [hosts that ship it](documentation/guides/PACKAGE_SUPPORT.md#declared-support). Use the tool's own account or approved secret store. Check credentials by presence only. Never source `.env` or read it for credentials. Follow the [bundled reader instructions](skills/_shared/orchestration-guide.md#environment-variables-from-env).

| Input | Where and when | Default and effect |
|---|---|---|
| `CLAUDNA_ATTACHMENTS_REPO` | [File GitHub issue](skills/file-github-issue/SKILL.md), before attaching a screenshot | Unset prompts once. `owner/repo` selects a **public** repository for image commits. Skipping leaves a local path that readers cannot render remotely. Confirm the image is approved for public sharing. |
| `CLAUDNA_CHROMIUM_SANDBOX` | [QA crawl](skills/qa/deep-crawl.md) and [video recipe](skills/_shared/visual-evidence.md), when Chromium starts | Unset, or any value but `0`, keeps Chromium's own sandbox on. `0` turns it off, and the run says so. Use it only where the sandbox cannot start, such as in some containers, when running as root, or with a downloaded Chromium on Ubuntu 23.10 or later. |
| `CLAUDRON_VAULT_PATH` | [Claudron](skills/_shared/documentation-standard.md), before session open or vault access | An explicit vault path persists on resume. Without a recorded path, harvest discovers the vault from the session's latest working directory. |
| `SHARED_DOCS_PATH` | [Raw shared docs](skills/init/SKILL.md) without the engine | Raw tree path. Otherwise consult the project's shared documentation instructions. |
| `BOT_ID`, `BOT_NAME`, `FLEET_NAME`, `CLAUDLOBBY_FLEET` | Fleet launcher, Claude Code and Codex session opening | Optional actor labels. Bot ID signals a bot. Fleet name takes precedence over the legacy fleet variable. Keep launcher values intact. |
| `FLEET_STATE_PATH` | [Ironclad](skills/ironclad/SKILL.md) dispatch | Normally unset outside a fleet. The composed `fleet-dispatch-capability` protocol selects fleet dispatch. A path alone triggers a warning. |
| GitHub CLI account | GitHub workflows and briefing | Use existing `gh` authentication and verify the target repository. [Activity reporting](skills/github-activity-report/SKILL.md) supplies `SCOPE`, `SINCE_DATE`, `UNTIL_DATE` and private `OUT` per run. |
| Notion MCP | [Publish to Notion](skills/publish/SKILL.md#adapter-notion) | Required only for a selected Notion export. Confirm the destination before creating a page. |
| `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET` | [Modal](skills/modal/SKILL.md) environment | Use configured authentication, or the pair for headless use. [Debugging](skills/modal/logs.md) supports per-command `MODAL_LOGLEVEL=DEBUG` and `MODAL_TRACEBACK=1`. |
| `VERCEL_TOKEN` | [Vercel](skills/vercel/SKILL.md) environment | Optional alternative to an existing CLI login. Verify the linked project before a deploy. |
| Railway CLI account | [Railway](skills/railway/SKILL.md) | Check the existing login and linked project, service and environment before use. |
| `NEON_API_KEY`, `NEON_PROJECT_ID`, `NEON_ORG_ID` | [Neon](skills/neon/SKILL.md) CLI | Use CLI login or environment authentication. Select the project and organization separately for management operations. |
| `PGSERVICE`, `DATABASE_URL`, `PGHOST`, `PGPASSWORD`, `PGDATABASE` | [PostgreSQL target discovery](skills/neon/SKILL.md) | Follow the skill's service, URL and libpq precedence. Project files can supply `DATABASE_URL`, `NEON_PROD_URL`, `NEON_DATABASE_URL`, `POSTGRES_URL`, `PG_URL` or `NEON_DEV_URL`. For development requests check `NEON_DEV_URL` first in those files. Treat other targets as production. |
| `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_PASSWORD` | [dbt](skills/dbt/SKILL.md) | Example names only. Follow the project's `profiles.yml`. For separate SnowSQL setup, select the connection, login, absolute private key path, role and warehouse in the [template](snowflake/snowsql-config-template). |

## Skill flags

These switches apply to one invocation. Leave them out to keep the linked skill's normal flow. Check its modes and allowed values before use. Where supported, `--auto` requests non-interactive execution. It grants no extra authority. Generated reports normally stay in private artifacts. Choose external destinations explicitly.

A skill that has a `help.md` answers `--help` with its options and examples and starts nothing. If a goal or note names `--help` as a
word, the help may be shown instead; send it again in other words.

| Skill | Switches | What to decide |
|---|---|---|
| [adversarial-review](skills/adversarial-review/SKILL.md) | `--dispatch` `--output` | Request multiple reviewers and choose the destination. |
| [audit](skills/audit/SKILL.md) | `--auto` `--output` | Select interaction and reporting after choosing a lens. |
| [build](skills/build/SKILL.md) | `--source` `--auto` `--fold` | Select the plan, choose interaction or apply verified findings to an existing PR. |
| [capture](skills/capture/SKILL.md) | `--type` `--title` `--project` `--fleet` `--tags` `--full` `--review` `--auto` | Override metadata or inferred scope, retain full content or review drafts. Review requires a person and refuses `--auto`. |
| [claudron](skills/claudron/SKILL.md) | `--project` `--fleet` `--limit` `--vault` `--auto` | Check scope, result limit and vault for the selected verb. [Lookup](skills/claudron/lookup.md) also offers `--include-archived` and `--include-expired`. |
| [development-retro](skills/development-retro/SKILL.md) | `--output` | Choose report destination. |
| [extract-system-spec](skills/extract-system-spec/SKILL.md) | `--budget` `--depth` `--out` | Set a preflight token estimate threshold, select depth and choose an export path. Full-system runs always require confirmation. |
| [deliver](skills/deliver/SKILL.md) | `--resume` `--auto` `--merge` `--admin` `--review-target` `--continue-above-target` `--rounds` `--no-referee` | Resume selected work, pass review settings to Polish per slice and specify ordinary or explicitly authorized admin landing. |
| [forge](skills/forge/SKILL.md) | `--output` `--auto` `--reforge` | Choose plan destination, interaction or revision of an existing plan. |
| [index](skills/index/SKILL.md) | `--validate-only` `--recursive` `--fix` `--stale` | Check without rebuilding, traverse subdirectories, fill missing fields or flag age. |
| [investigate-app](skills/investigate-app/SKILL.md) | `--output` | Keep findings private, present them in chat or export a sanitized report. |
| [ironclad](skills/ironclad/SKILL.md) | `--loops` `--lens` `--auto` | Bound plan review cycles or select one lens. Implementation PRs get one pass. |
| [polish](skills/polish/SKILL.md) | `--auto` `--review-target` `--continue-above-target` `--rounds` `--no-referee` | Choose interaction and [review settings](skills/polish/SKILL.md#review-settings). At the target (default 1), defer Low and Medium except for covered Mediums in the first round on inherited defaults. Continue for High and Critical by default. Only an explicit limit caps rounds across fixes and resumes. |
| [product-enhance](skills/product-enhance/SKILL.md), [product-vision](skills/product-vision/SKILL.md), [weigh-development-paths](skills/weigh-development-paths/SKILL.md) | `--auto` `--output` | Choose interaction and report destination. |
| [promotion-intake](skills/promotion-intake/SKILL.md) | `--dry-run` `--auto` | Preview or run unattended from a source checkout. |
| [publish](skills/publish/SKILL.md) | `--to` `--dir` `--update` `--repo` `--dry-run` | Select destination and create or update target, or preview without publishing. |
| [qa](skills/qa/SKILL.md) | `--auto` `--deep` `--output` `--url` `--local` | Only crawl supports unattended runs. Choose a URL or local server and output destination. Every crawl clicks visible buttons; deep mode also fills and submits forms and simulates chats. With `--auto`, both happen only on a site that runs on this computer. |
| [recall](skills/recall/SKILL.md) | `--project` `--limit` `--full` `--include-stale` | Select scope, results per tier, full text and stale notes. |
| [review-work](skills/review-work/SKILL.md) | `--private` | Review pinned PRs without prompting or posting. |
| [session](skills/session/SKILL.md) | `--auto` `--group` `--since` `--repo` `--bot` `--limit` `--json` `--wait-closed` | Choose interaction, filter [history](skills/session/history.md), group recurring failures or request structured output. |
| [ship](skills/ship/SKILL.md) | `--auto` `--admin` | In merge mode, choose interaction and request scoped admin use. Checks still apply. |
| [worktree](skills/worktree/SKILL.md) | `--apply` `--strip-node-modules` | Prune previews by default. Check the removal list before applying or stripping dependencies. |

For positional modes and prerequisites, use the [full skill catalog](documentation/guides/PACKAGE_SUPPORT.md#declared-support). For an individual store operation run `python3 -B "<loaded-package>/lib/claudna/session_store" --help`, then the selected verb with `--help`. Those arguments apply only to that command.

## Referee

Polish owns the decision. Deliver forwards `--no-referee`. New runs prefer the
referee, resumes keep the recorded choice, and older runs without a choice keep
ordinary behavior. The current release has no qualified route. A preference never
starts a call by itself. There are no model flags or background outcome logs.

Each material dispute can cost one fresh native worker call. A separate call can assess the
remaining eligible advisory findings as a group. A qualified ruling may end cleanup
early or justify a specific extra round with verified progress. An explicit
`--continue-above-target high` or `critical` excludes all advisory fixes at and
after the target. Hard limits, required work and independent approval always apply.
Same-model adjudication requires explicit run-scoped consent. An opt-out overrides
that consent. See [referee verification](documentation/guides/REFEREE_VERIFICATION.md).
