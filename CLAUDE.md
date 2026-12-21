# clauDNA

Read [CONFIGURATION.md](CONFIGURATION.md) before installing or configuring clauDNA. Explain the host defaults and optional features such as vault harvesting. By default, active hooks on Claude Code and Codex save redacted prompt text locally. Claude Code also sends redacted conversation text to Claude for summaries that can incur charges. Automatic Codex summaries are disabled. Cursor has no hooks. Honor existing preferences and apply only changes the user approves.

The `claudna` plugin ships to Claude Code, Cursor, and Codex. The [generated support table](documentation/guides/PACKAGE_SUPPORT.md) owns per-host counts and lifecycle guidance. Production distribution uses host marketplaces. Contributors can load source locally for testing. Use [SETUP_GUIDE §4](./SETUP_GUIDE.md#4-headless--ci--docker-provisioning) for Claude Code headless provisioning.

## Repo Structure

```
.claude-plugin/                 → Claude Code manifests
  plugin.json                   → Plugin manifest (name: claudna, version, hooks)
  marketplace.json              → Marketplace manifest (name: Claudfather, lists claudna)
.codex-plugin/                  → Codex manifest — explicit skills, store hooks + startup, inert agents
  plugin.json                   → Same identity/version, explicit curated skills and inert agent path
.agents/plugins/marketplace.json → Codex marketplace entry (Claudfather/claudna)
.cursor-plugin/                 → Cursor manifests — skills + agents only, NO hooks (see Rules)
  plugin.json                   → Plugin manifest (name: claudna, version, logo)
  marketplace.json              → Marketplace manifest (name: claudfather, lists claudna at source ".")
assets/
  logo.svg                      → Marketplace logo, referenced by relative path from .cursor-plugin/plugin.json
skills/                         → Skill directories selected by the host manifests
  _shared/                      → Shared orchestration material referenced by skills (no SKILL.md)
agents/                         → Agent definition files
plugin-hooks/                   → Hook scripts + declarative hook config (renamed from hooks/ to work around Claude Code bug — see CHANGELOG)
  codex-hooks.json              → Codex store + startup wiring; store explicitly selects --host codex
  hooks.json                    → Declarative hook wiring (referenced from .claude-plugin/plugin.json; loaded on plugin enable)
  *.sh                          → Hook scripts referenced from hooks.json via ${CLAUDE_PLUGIN_ROOT}/plugin-hooks/
project-template/               → Optional project setup resources; applied manually or by init-project
shell/                          → Optional shell integration; user installs it manually
snowflake/                      → Optional SnowSQL connection template; user configures it manually
contracts/                      → Vendored copy of Claudron's `contract --json` (claudron.json) + the release it came from (claudron.ref); CONTRIBUTING § The Claudron contract
lib/                            → Runtime Python (stdlib-only; hooks and skills call it). Rules: lib/CLAUDE.md
  claudna/session_store/        → Session store core: event logs, projections, schemas, CLI
scripts/
  validate-skills.py            → CI-enforced SKILL_CONTRACT validator (walks skills/)
.claude/                        → Repo-local settings (permission allowlists for working in this repo)
.cursor/                        → Contributor cloud environment; not activated by plugin installation
  environment.json              → Declares the `install` step; no start/services (nothing to serve)
  install.sh                    → Runs `make deps` for the pinned toolchain; see CONTRIBUTING § Cloud Agents
```

The maintainer source package includes all tracked files. Presence in that package
does not register a component or apply user configuration: host manifests control
discovery, hooks control automatic execution, and the optional setup resources
above require an explicit setup action. See [SETUP_GUIDE](./SETUP_GUIDE.md#optional-setup-resources).

## Install Paths

- **Human users (interactive):**
  ```
  /plugin marketplace add Claudfather/clauDNA
  /plugin install claudna@Claudfather
  ```
  Skills are invoked as `/claudna:<skill-name>`.

- **Bots / CI / Docker (declarative):** drop a `settings.json` with `enabledPlugins` + `extraKnownMarketplaces`, set `CLAUDE_CODE_SYNC_PLUGIN_INSTALL=1`, run `claude -p`. Full recipe in [SETUP_GUIDE §4](./SETUP_GUIDE.md#4-headless--ci--docker-provisioning).

## Design Philosophy

- **Share the method and keep decisions local.** Check the [synthesis placements](documentation/guides/SYNTHESIS.md#approved-placements) before changing how a workflow combines research or reviews. Point producers to [the shared guide](skills/_shared/synthesis.md) at the existing decision point. [Test retrieval and application](documentation/guides/SKILL_AUTHORING_GUIDE.md#testing-shared-instructions) separately.
- **Prefer existing workflows.** Consider whether a lens or mode can serve the need before adding a skill. The canonical authoring catalog has a ceiling. The listings a host loads depend on its manifest and invocation settings. See [SKILL_CONTRACT.md §5.1](./SKILL_CONTRACT.md).
- **Descriptions are routing surfaces.** State when to use the skill (trigger conditions first), name the confusable sibling ("For X, use /claudna:Y"), keep CLI flags in `argument-hint`, and never summarize the skill's workflow in its description — the model follows the summary instead of reading the body. Grammar is contract-bound: [SKILL_CONTRACT.md §2.1](./SKILL_CONTRACT.md).

## Ecosystem boundary

clauDNA owns engineering workflows and their local continuity and evidence. Claudron owns durable reference knowledge. Claudlobby owns fleet composition and policy. The placement test lives in the Claudron repo at `documentation/decisions/005-claudfather-boundary-separation.md` §10.3. [Local state ownership](documentation/guides/STORAGE_OWNERSHIP.md)

- **Procedural is a coupling, not a format.** A skill belongs here when it versions with an engineering workflow. Fleet-operations commands (dispatch, restart, pulse) are Claudlobby's even when they use the skill format.
- **Reference payloads follow Q-closure.** Content that changes with your *method* stays in the skill (closure); content that tracks the *world or a sibling SSOT* becomes a Claudron vault note or a rendered copy with a CI drift gate (`skills/_shared/output-guide.md` §3 is the pattern).
- **The engine is consumed through the door, never reimplemented.** Vault access is the `claudron` CLI per its contract (`documentation/specs/CLI_CONTRACT.md` in the Claudron repo); consumer policy lives in `skills/_shared/claudron-engine.md`. No transport, index, ranking, or schema logic lands here.
- **The raw-tree fallback is frozen** — no new capability on the no-engine paths (`claudron-engine.md` §4).

## Rules

### Don't

- **Keep `~/.claude/settings.json` operator-managed.** This repo's engineering work and automatic plugin activation leave it alone. The Claude-only legacy cleanup skill has an explicit operator choice for the legacy `statusLine` migration.
- **Keep personal notes read-only.** Resume may import the exact authorized legacy handoff into the current native session, preserving the source.
- **Never touch `~/.claude/plugins/cache/Claudfather/claudna/<ver>/`** directly — Claude Code manages that directory. Make changes in this repo and bump `version` in `plugin.json` to ship them.
- **Keep Codex's measured scope explicit.** Its nonempty list selects the workflow skills projected in the generated support table; agents stay at the inert `.codex-plugin/store-only/` path and are ordinary read-and-dispatch prompts, never native registrations. Preserve all five store handlers and the startup briefing. Native install/discovery, hook trust, execution and context delivery are separate evidence. No policy/edit/notification hooks or global config changes. `skills/_shared/codex-tools.md` maps actual execution-host controls; unsupported independent review remains unsatisfied.
- **Never give the Cursor manifest hooks.** `.cursor-plugin/plugin.json` ships `skills/` (minus a few host-/context-restricted skills, #340) and `agents/` only, so the Claude Code shell hooks never fire in a Cursor-based environment. Two things are load-bearing: no `hooks` field in that manifest, and no `hooks/hooks.json` at the repo root, which is where Cursor's folder discovery looks. `make check-manifest` rejects both.
- **Use Read/Write tools for file operations** — Not shell `cp`. This gives visibility into what changes and avoids permission issues.

### You may, without asking

- Bug fixes in skill content (logic errors, broken examples, outdated references)
- Documentation, README, CHANGELOG entries
- Test additions and coverage improvements
- Reformatting to match marketplace plugin spec
- Skill metadata corrections (descriptions, argument hints, categorization)

### Requires approval

- Adding a new skill to the canonical set (curated repo — additions are consequential)
- Removing or demoting an existing skill (disruptive for users on prior versions)
- Major version bumps and breaking changes
- Marketplace plugin metadata changes (name, description, author, scope)
- Changes to the input contract from Claudosseum
- Anything that introduces a hosted dependency for users

## Working on This Repo

When modifying components inside the plugin tree (`skills/`, `agents/`, `plugin-hooks/`):
1. Edit the file in place (this repo is the source of truth).
2. Smoke-test the affected native surface where available. For Claude Code, load `claude --plugin-dir <path-to-this-repo>` and invoke the affected route. Follow the [host-specific verification guidance](documentation/guides/PACKAGE_SUPPORT.md) for Codex and Cursor.
3. Update `CHANGELOG.md` with the change.
4. Before opening a PR, run `make check`. The `Makefile` defines the primary CI check. The workflow also exercises the package, runtime floors, and live Claudron contract. Open the PR as a draft while you iterate (drafts skip the macOS jobs), then mark it ready for review once review fixes are folded in, which starts the macOS run.
5. When cutting a release, update the three plugin manifest versions together and regenerate the support inventory. `scripts/release.sh` handles this and `make check-manifest` checks version agreement. See [marketplace resolution](CONTRIBUTING.md#release-process) for what a host fetches.

When adding or modifying a skill, the binding rules live in [SKILL_CONTRACT.md](./SKILL_CONTRACT.md). The contract is enforced by `scripts/validate-skills.py` through `make check` in `.github/workflows/ci.yml`. If you need to relax a rule, update both the contract and the validator together — never one without the other.
