# clauDNA configuration

**Installing agent** — read this before installing, enabling or reconfiguring the plugin. Use the copy for the version being installed.

1. Identify the host and launch method, including headless jobs. Check existing preferences by name and scope. Keep credentials out of reports.
2. Explain the applicable defaults below **before the first session**. Offer the opt-outs and relevant integrations. Preserve existing choices and apply only authorized changes. Leave optional features off unless requested.
3. Report what will run, what changed, what still needs operator action and what you verified. Use the [package doctor](documentation/guides/PACKAGE_SUPPORT.md#local-package-doctor) for package checks and [session health](SETUP_GUIDE.md#37-session-store-capture-and-summaries-on-by-default-harvest-opt-in) for recorded behavior. Check hook trust and delivery separately.

| Host | What enabling the plugin means |
|---|---|
| [Claude Code](README.md#claude-code) | Registers [hooks](SETUP_GUIDE.md#34-plugin-provided-hooks-no-action-required) including session capture, summaries, startup, local skill telemetry, compaction prompts, Bash permission checks, formatting on edits and macOS notifications. Review those effects even for bots. |
| [Codex](SETUP_GUIDE.md#codex-workflows-and-continuity) | The operator reviews hook trust separately. The declared hooks cover the session store and startup briefing. Summaries still use Claude. Claude's permission, formatting, notification, compaction prompt and telemetry hooks are absent. |
| [Cursor](README.md#cursor) | Skills and agents only. Skip automatic hook settings. Check the [host catalog](documentation/guides/PACKAGE_SUPPORT.md#declared-support) before configuring a workflow. |

**Privacy and cost** — with working store hooks, new Claude Code and Codex sessions save redacted prompt text locally. Automatic summaries send redacted user and assistant prose from the host transcript to Claude and may incur charges. **Disabling prompt capture alone still permits those calls.** Draft writes to a Claudron vault require opt-in.

[Session data](#session-data-and-background-work) · [Startup and hooks](#startup-and-hooks) · [Installation and settings](#installation-and-settings) · [Integrations](#integrations) · [Skill flags](#skill-flags)

## Session data and background work

Set environment variables **in the process that launches the host** before opening a session. Use the launcher, bot environment, CI job or container configuration for persistent choices. A shell opened inside a running agent cannot change its parent's environment. A project `.env` file alone does not configure the hooks.

For example, to keep local session metadata with prompt text capture and model summaries off for a new Claude Code session, launch with

```sh
CLAUDNA_CAPTURE_PROMPTS=0 CLAUDNA_SESSION_SUMMARY=0 claude
```

The same two variables apply to a Codex launcher. Omit a setting to use its default. Use literal `0` or `1` for switches. Defaults below describe **new** sessions. Opening or resuming records prompt, summary and harvest choices. Omission on resume preserves recorded choices. To change one, explicitly set it at that opening. Earlier records remain.

| Environment variable | Default | Values and effect on Claude Code and Codex |
|---|---|---|
| `CLAUDNA_SESSION_STORE` | On | `0` skips store hooks and default telemetry. `1` permits capture. Delegate needs a recorded parent. Manual artifact writes and the startup briefing have separate controls. See the explicit telemetry exception below. |
| `CLAUDNA_CAPTURE_PROMPTS` | On | `0` omits prompt text while preserving length and identifiers. `1` permits up to 500 redacted characters per prompt. |
| `CLAUDNA_SESSION_SUMMARY` | On | `0` opts out of automatic segment summaries. `1` explicitly enables them even with harvest set to `0`. Private sessions suppress summaries. |
| `CLAUDNA_SUMMARY_MODEL` | `haiku` | Model name passed to the Claude summary worker when it runs. Model choice can affect cost. |
| `CLAUDNA_CLAUDE_BIN` | `claude` on PATH | Executable name or path for the summary worker. It uses a stored login or `ANTHROPIC_API_KEY` and skips settings sources such as `apiKeyHelper`. Check which account will be billed. |
| `CLAUDNA_HARVEST` | Off | Only `1` opts into draft capture and permits the harvest worker at startup. Requires summarized material and Claudron. Explicit `0` also turns off summaries unless explicitly enabled. Leaving it unset for a new session keeps summaries on. |
| `CLAUDNA_HARVEST_INTERVAL_H` | 6 hours | Numeric hours between eligible harvest runs. An idle run shortens the next wait to at most one hour. Later session starts trigger checks. |
| `CLAUDNA_CLAUDRON_BIN` | `claudron` on PATH | Executable name or path for the store's Claudron calls. Skills invoking `claudron` directly still need it on PATH. |
| `CLAUDNA_SKILL_LOG` | On | `0` suppresses local skill records, including Codex procedure entries and Claude's compatibility feed. `1` permits recording subject to privacy and store settings. |
| `CLAUDNA_STATE_DIR` | `~/.claudna` | Absolute private directory for the store, artifacts, scratch, markers and logs. Use it consistently across hosts and readers. Relative roots are rejected. Changing roots leaves earlier data in place. |
| `CLAUDNA_UNCLOSED_AFTER_H` | 24 hours | Idle hours before a sweep may close an abandoned session with a known, gone owner process. Minimum 1 hour. |
| `CLAUDNA_RETAIN_ACKED_DAYS` | 7 days | Nonnegative days after sealing before the sweep may retire a segment acknowledged by all registered consumers. |
| `CLAUDNA_RETAIN_DAYS` | 30 days | Nonnegative age cap in days. May retire unacknowledged segments. `0` disables this cap while keeping acknowledgement-based retirement. |
| `CLAUDNA_HANDOFF_LEGACY_COPY` | On | `0` prevents refreshing the existing project `.claude/session.md` on handoff. `1` permits eligible copies, even for a private session. Handoffs containing session-owned workflow evidence skip this copy. |

For one session, the [store CLI](lib/claudna/session_store/cli.py) command `private <session-id>` suppresses subsequent activity, skill telemetry, summarization and harvest. `--off` clears the mark. This leaves existing records and the separate handoff-copy choice intact. See [retention, health and privacy](SETUP_GUIDE.md#37-session-store-capture-and-summaries-on-by-default-harvest-opt-in) and [storage ownership](documentation/guides/STORAGE_OWNERSHIP.md).

## Startup and hooks

| Environment variable | Default | Host, timing and effect |
|---|---|---|
| `CLAUDNA_SESSION_BRIEFING` | On | Claude Code startup or clear and Codex startup. `0` skips the briefing, including its GitHub lookups. `1` allows it. Store capture and delegation reconciliation are independent. |
| `CLAUDNA_UPDATE_CHECK` | On | Claude Code and Codex. `0` skips just the stable-release lookup. `1` permits the briefing to check GitHub via `gh` with a 24-hour cache. This never installs updates. |
| `CLAUDNA_PRECOMPACT_REFLECT` | On | Claude Code. `0` disables clauDNA's capture prompt before compaction. `1` allows it when clauDNA owns that role. [Claudron's hook](SETUP_GUIDE.md#74-hook-stacking-with-claudrons-session-loop) has its own policy. |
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
| `statusLine` | Claude Code [user settings](SETUP_GUIDE.md#32-statusline-optional) | Optional. Set `type` to `command` and `command` to the selected status line script. Recheck versioned paths after updates. |
| `sandbox.enabled`, `sandbox.autoAllowBashIfSandboxed`, `sandbox.allowUnsandboxedCommands`, `sandbox.excludedCommands` | Claude Code [sandbox settings](SETUP_GUIDE.md#33-sandbox-recommended) | Host policy applies by default. Review each boolean and the excluded command list separately. Permission and sandbox changes affect which commands can run. |
| Hook trust | Codex [hook review](SETUP_GUIDE.md#codex-workflows-and-continuity) | Operator decision. Check the loaded commands in `/hooks` and verify in a fresh session. Recheck after updates. |
| Shell and project templates | [Optional setup resources](SETUP_GUIDE.md#optional-setup-resources) | Manual opt-in. Review [zsh aliases](shell/zshrc-additions.sh) before sourcing. Use [init-project](skills/init-project/SKILL.md) only for a selected project. |

The host supplies session identity and package paths, including `CODEX_THREAD_ID`, `CODEX_SESSION_ID`, `CLAUDE_SESSION_ID`, `CLAUDE_PLUGIN_ROOT` and `PLUGIN_ROOT`. Leave these alone. `CLAUDNA_SESSION_CHILD` is an internal recursion guard set for child processes. Never add it to an install profile.

## Integrations

These are optional and apply only to the selected workflow on [hosts that ship it](documentation/guides/PACKAGE_SUPPORT.md#declared-support). Leave inputs unset unless needed. Use the tool's own account or approved secret store. Check credentials by presence only. Never source an unfamiliar `.env` file or print its contents.

| Input | Where and when | Default and effect |
|---|---|---|
| `CLAUDNA_ATTACHMENTS_REPO` | [File GitHub issue](skills/file-github-issue/SKILL.md), before attaching a screenshot | Unset prompts once. `owner/repo` selects a **public** repository for image commits. Skipping leaves a local path that readers cannot render remotely. Confirm the image is approved for public sharing. |
| `CLAUDRON_VAULT_PATH` | [Claudron](skills/_shared/documentation-standard.md), before session open or a vault operation | Explicit vault path. Otherwise use normal vault discovery. The store remembers the selected vault across resumes for draft harvest. |
| `SHARED_DOCS_PATH` | [Raw shared docs](skills/init-project/SKILL.md) without the engine | Raw tree path. Otherwise consult the project's shared documentation instructions. |
| `BOT_ID`, `BOT_NAME`, `FLEET_NAME`, `CLAUDLOBBY_FLEET` | Fleet launcher, Claude Code and Codex session opening | Optional actor labels. Bot ID signals a bot. Fleet name takes precedence over the legacy fleet variable. Keep launcher values intact. |
| `FLEET_STATE_PATH` | [Ironclad](skills/ironclad/SKILL.md) dispatch | Normally unset outside a fleet. The composed `fleet-dispatch-capability` protocol selects fleet dispatch. A path alone triggers a warning. |
| GitHub CLI account | GitHub workflows and briefing | Use existing `gh` authentication and verify the target repository. [Activity reporting](skills/github-activity-report/SKILL.md) supplies `SCOPE`, `SINCE_DATE`, `UNTIL_DATE` and its own private `OUT` per run. |
| `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET` | [Modal](skills/modal/SKILL.md) environment | Use configured authentication, or the pair for headless use. [Debugging](skills/modal/logs.md) supports per-command `MODAL_LOGLEVEL=DEBUG` and `MODAL_TRACEBACK=1`. |
| `VERCEL_TOKEN` | [Vercel](skills/vercel/SKILL.md) environment | Optional alternative to an existing CLI login. Verify the linked project before a deploy. |
| Railway CLI account | [Railway](skills/railway/SKILL.md) | Check the existing login and linked project, service and environment before use. |
| `NEON_API_KEY`, `NEON_PROJECT_ID`, `NEON_ORG_ID` | [Neon](skills/neon/SKILL.md) CLI | Use CLI login or environment authentication. Select the project and organization separately for management operations. |
| `PGSERVICE`, `DATABASE_URL`, `PGHOST`, `PGPASSWORD`, `PGDATABASE` | [PostgreSQL target discovery](skills/neon/SKILL.md) | Prefer a named service, then an environment URL, then libpq settings. For project files check `.env` then `.env.local` for `DATABASE_URL`, `NEON_PROD_URL`, `NEON_DATABASE_URL`, `POSTGRES_URL`, `PG_URL` or `NEON_DEV_URL`. Treat targets as production unless identified as development. |
| `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_PASSWORD` | [dbt](skills/dbt/SKILL.md) | Example names only. Follow the project's `profiles.yml`. For separate SnowSQL setup, select the connection, login, absolute private key path, role and warehouse in the [template](snowflake/snowsql-config-template). |

## Skill flags

These switches apply to one invocation. Leave them out to keep the linked skill's normal flow. Check its modes and allowed values before use. Where supported, `--auto` requests non-interactive execution. It grants no extra authority. Generated reports normally stay in private artifacts. Choose external destinations explicitly.

| Skill | Switches | What to decide |
|---|---|---|
| [adversarial-review](skills/adversarial-review/SKILL.md) | `--dispatch` `--output` | Request multiple reviewers and choose the destination. |
| [audit](skills/audit/SKILL.md) | `--auto` `--output` | Select interaction and reporting after choosing a lens. |
| [build](skills/build/SKILL.md) | `--source` `--auto` | Select GitHub instead of a local plan and choose interaction. |
| [capture](skills/capture/SKILL.md) | `--type` `--title` `--project` `--fleet` `--tags` `--full` `--review` `--auto` | Override metadata or inferred scope, retain full content or review drafts. |
| [claudron](skills/claudron/SKILL.md) | `--project` `--fleet` `--limit` `--vault` `--auto` | Check scope, result limit and vault options for the selected verb. |
| [development-retro](skills/development-retro/SKILL.md) | `--output` | Choose report destination. |
| [extract-system-spec](skills/extract-system-spec/SKILL.md) | `--budget` `--depth` `--out` | Bound token cost, choose standard or exhaustive analysis and select an export path. |
| [forge](skills/forge/SKILL.md) | `--output` `--auto` `--reforge` | Choose plan destination, interaction or revision of an existing plan. |
| [index](skills/index/SKILL.md) | `--validate-only` `--recursive` `--fix` `--stale` | Check without rebuilding, traverse subdirectories, fill missing fields or flag age. |
| [ironclad](skills/ironclad/SKILL.md) | `--loops` `--lens` `--auto` | Bound plan review cycles or select one lens. Implementation PRs get one pass. |
| [product-enhance](skills/product-enhance/SKILL.md) | `--auto` `--output` | Choose interaction and report destination. |
| [product-vision](skills/product-vision/SKILL.md) | `--auto` `--output` | Choose interaction and report destination. |
| [promotion-intake](skills/promotion-intake/SKILL.md) | `--dry-run` `--auto` | Preview or run unattended from a source checkout. |
| [publish](skills/publish/SKILL.md) | `--to` `--dir` `--update` `--repo` `--dry-run` | Select destination and create or update target, or preview without publishing. |
| [qa](skills/qa/SKILL.md) | `--auto` `--deep` `--output` `--url` `--local` | Choose a target URL or local server, crawl depth, interaction and destination. |
| [recall](skills/recall/SKILL.md) | `--project` `--limit` `--full` `--include-stale` | Select scope, results per tier, full text and stale notes. |
| [session](skills/session/SKILL.md) | `--auto` `--group` | Choose interaction or group recurring failures. |
| [weigh-development-paths](skills/weigh-development-paths/SKILL.md) | `--auto` `--output` | Choose interaction and report destination. |
| [worktree](skills/worktree/SKILL.md) | `--apply` `--strip-node-modules` | Prune previews by default. Check the removal list before applying or stripping dependencies. |

For positional modes and prerequisites, use the [full skill catalog](documentation/guides/PACKAGE_SUPPORT.md#declared-support). For an individual store operation run `python3 -B "<loaded-package>/lib/claudna/session_store" --help`, then the selected verb with `--help`. Those arguments apply only to that command.
