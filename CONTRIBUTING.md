# Contributing to clauDNA

Thanks for your interest in improving clauDNA. This guide covers the ways you can contribute and the workflow for each.

## Ways to Contribute

### Report a Bug

Found a skill that errors out, a hook that misfires, or incorrect documentation? [Open a bug report](https://github.com/Claudfather/clauDNA/issues/new?template=bug-report.yml). Include the skill name, steps to reproduce, and what you expected vs. what happened.

### Request a Skill

Have a workflow that would benefit from a dedicated skill? [Open a skill request](https://github.com/Claudfather/clauDNA/issues/new?template=skill-request.yml). Describe the use case, when the skill should trigger, and what the output should look like.

Before requesting, ask whether the capability could be a lens or mode inside an existing skill — clauDNA treats skills as thinking frameworks, not SKUs, and favors consolidation over new entries (see the Design Philosophy in the [README](./README.md#design-philosophy)).

### Suggest an Improvement

See a way to make an existing skill better? [Open an improvement issue](https://github.com/Claudfather/clauDNA/issues/new?template=improvement.yml). Point to the skill, explain what's wrong or missing, and propose a fix.

### Contribute Code

Ready to write code? Read on.

## Development Workflow

### Setup

```bash
git clone https://github.com/Claudfather/clauDNA.git
cd clauDNA
```

No build step. The repo is a plugin — skills are markdown files, hooks are shell scripts, and validation is plain Python. One-time setup for the check toolchain (in your Python environment of choice):

```bash
make deps   # python3 -m pip install -r requirements-dev.txt
```

Every check-set target invokes its tool as `python3 -m <tool>` rather than by bare name. That is deliberate: `make deps` usually has no writeable system site-packages, so pip does a user install and the `ruff`/`pytest` console scripts land in `~/.local/bin`, which is not always on PATH. Going through the interpreter means `make check` works regardless, and resolves the tools in the same interpreter they were installed for. Keep new targets in that style.

Release qualification deliberately uses a private HOME and excludes user-site packages. For that maintainer workflow, install the same pinned dependencies in a Python 3.12 virtual environment as described in the [package release guide](documentation/guides/PACKAGE_RELEASE.md). Qualification preflights the selected interpreter; `release.sh` performs that check before changing files or committing a version bump. Ordinary `make check` retains its user-install support.

The primary CI job runs `make check` under Python 3.12 on pull request open,
synchronize, reopen and label events, and on pushes to `main`. Main pushes set
`FULL_VALIDATE=1`. PRs ordinarily scope skill errors to touched skills, with full
validation for overrides, rule inputs and shared skill files. See [SKILL_CONTRACT §5](SKILL_CONTRACT.md#5-validation).
Separate jobs qualify the package on macOS, test runtime compatibility on Linux
and macOS, and exercise the pinned and older Claudron releases. Define check
commands in Makefile targets.

The checked-in `.claude/settings.json` configures contributors working in this
checkout. Plugin activation and ordinary repository work leave user-managed
settings alone. The separate legacy cleanup procedure can migrate a legacy
`statusLine` only with the operator's consent.

### Cloud Agents

[`.cursor/environment.json`](./.cursor/environment.json) makes the repo ready to work in from the first prompt in a [Cursor Cloud Agent](https://cursor.com/docs/cloud-agent/setup). It declares one `install` step — [`.cursor/install.sh`](./.cursor/install.sh), which runs `make deps` — so an agent boots with the same pinned toolchain CI uses. The requirements list is not duplicated there; the toolchain stays defined once, in `requirements-dev.txt`.

There is no `start` command and no `terminals`, because the repo has no server or service to run. The install script also creates `~/.local/bin` before pip installs into it, so login shells add it to PATH and a bare `ruff` works interactively. Nothing in it needs secrets.

### Making Changes

1. **Create a branch** off `main`:
   ```bash
   git checkout main && git pull --ff-only
   git checkout -b feat/your-change
   ```

2. **Edit the source files.** The repo structure:
   - `skills/<name>/SKILL.md` — skill definitions (see [SKILL_CONTRACT.md](./SKILL_CONTRACT.md))
   - `agents/` — agent persona definitions (see [AGENT_CONTRACT.md](./AGENT_CONTRACT.md))
   - `plugin-hooks/` — hook scripts + `hooks.json` wiring
   - `scripts/` — validation and release tooling

3. **Smoke the affected host** when changing a skill, hook, or host integration.
   For Claude Code, load the checkout with `claude --plugin-dir /path/to/clauDNA`,
   then run the affected workflow. Follow the [support guide](documentation/guides/PACKAGE_SUPPORT.md)
   for Codex and Cursor. Record what the host actually discovered or executed.

4. **Run the full check-set:**
   ```bash
   make check
   ```
   This is the primary CI check-set, defined in the [Makefile](./Makefile).
   Run individual targets while iterating. The integration checker reports
   conventions and reference issues. Reproduce a full-validation PR label with
   `PR_LABELS=full-validate make check`. For routing changes, run the deterministic
   floor with `make routing-eval-codex`. The separate paid Claude Code evaluation
   is available via `make routing-eval` with credentials or the `routing-eval` label
   on an eligible PR targeting `main` that touches routing inputs.

5. **Update CHANGELOG.md** — add your change under the `[Unreleased]` section following the [Keep a Changelog](https://keepachangelog.com/) format.

6. **Open a PR** against `main`. Fill out the PR template.

### Writing a New Skill

Every skill must satisfy [SKILL_CONTRACT.md](./SKILL_CONTRACT.md). The short version:

- Lives in `skills/<name>/SKILL.md`
- Starts with YAML frontmatter: `name` (must match directory), `description` (20-500 chars, begins with `Use ` — when/at/before/after/to, per SKILL_CONTRACT §2.1 rule 1)
- Body is at least 200 characters of markdown
- No hardcoded paths to `~/.claude/skills/`, `~/.claude/commands/`, or `~/.claude/agents/`
- `name` is globally unique across the repo
- Update the explicit Cursor and Codex manifest lists according to each host's eligibility rules in [SKILL_CONTRACT §2.2](SKILL_CONTRACT.md#22-host-and-context-scoping).
- Regenerate the support inventory with `python3 scripts/generate_package_support.py` and update routing fixtures when the change affects routing behavior. A skill Claude can pick needs a row in `tests/fixtures/routing-matrix.yaml`, with a sentence that a person would type; the comment above the newest rows says how to come by one.

When a skill combines research or reviews, check its [approved role](documentation/guides/SYNTHESIS.md#approved-placements)
and [test access to shared instructions](documentation/guides/SKILL_AUTHORING_GUIDE.md#testing-shared-instructions).
Keep the trigger and output in the caller and the reusable method in one place.

Run `make check-skills` for authoring violations, `make check-manifest` for host
selection, and `make check` before pushing.

### Modifying Hooks

Hook scripts live in `plugin-hooks/` and are wired via `plugin-hooks/hooks.json`. If you add a new hook:

1. Add the script to `plugin-hooks/`
2. Wire it in `hooks.json` with the correct event type and matcher
3. Test by loading the plugin locally — hooks activate automatically

The directory is named `plugin-hooks/` (not `hooks/`) to work around a Claude Code bug. Don't rename it.

## Testing Requirements

Before opening a PR, verify:

- [ ] `make check` passes (the primary CI check-set)
- [ ] You exercised the changed workflow on the affected host where applicable

### Configuration changes

Update [CONFIGURATION.md](CONFIGURATION.md) in the same change as a new control. Use a three-column table row. Put the exact backticked name in the first cell and include the default, accepted values, host, timing and consequences. For skill switches, link the skill's `SKILL.md` in the first cell and put each backticked flag in the second.

`make check-configuration` runs in `make check`. It compares literal `CLAUDNA_*` names in package sources, skill `requires` environment entries and `argument-hint` flags, installer environment assignments and settings examples with the reference. It checks the four introductory links too. Keep internal exceptions narrow and explained in [the checker](scripts/check_configuration.py). Reviewers still verify behavior, defaults, interactions and controls only described in prose.

### The Claudron contract

clauDNA drives the Claudron engine through its CLI, and mirrors a few parts of its schema (each memory home's sections, the capabilities harvest gates on, the summary schema's home enum). Two checks keep the two repos in step:

- **`make check`** checks those mirrors against `contracts/claudron.json`, a copy of `claudron contract --json` from the release `contracts/claudron.ref` names (`tests/test_claudron_contract.py`). No engine needed.
- **The `contract with Claudron` CI job** (`make deps-contract test-contract`) installs that release and runs `tests/test_claudron_live.py`: the copy must be exactly that engine's contract, and harvest must work end to end through it. Claudron's own CI runs the same file against every Claudron change (`CLAUDNA_CONTRACT=compat`), so a Claudron change that would break clauDNA fails there, before it ships.
- **The `harvest on Claudron <ref>` CI jobs** run the same file in `floor` mode against releases older than memory homes (`CLAUDRON_FLOOR_REFS` in the Makefile, down to the `claudron>=0.2` the skills declare), so the paths harvest keeps for older engines stay tested.

**Moving to a new Claudron release** is mostly automatic. When Claudron has a newer release, the daily `claudron-release` workflow moves to it on a `claudron/<tag>` branch and runs `make check` and the live suite there. GitHub Actions may not open PRs in this repo (#432), so the workflow then leaves one issue for the release, and a person or the fleet opens the PR from that branch, as the issue says. Later runs stop at that PR, or find the issue again while the branch waits. By hand: install the release, run `python3 scripts/sync_claudron_contract.py --ref <its tag>` (it writes the contract, the pin and the version in the two install lines, and re-renders output-guide §3's status table), run `python3 scripts/generate_package_support.py`, and commit the result along with whatever the move changes here. `make check` then tells you which mirror has to follow.

## PR Expectations

- **One concern per PR.** A skill fix and an unrelated hook change should be separate PRs.
- **Descriptive title.** Use conventional commits: `feat:`, `fix:`, `docs:`, `chore:`.
- **Fill out the PR template.** The checkboxes are there for a reason.
- **Version bumps.** When cutting a release, change `version` in all three plugin manifests together and regenerate the package support inventory. `make check-manifest` checks that the versions agree. See the [release process](#release-process) for the version bump and the commit a marketplace entry resolves.
- **CI must pass.** Run `make check` before pushing and check the separate CI job results on the PR.

## Release Process

Maintainers running from a plain shell use `scripts/release.sh --standalone` to cut releases.

```bash
./scripts/release.sh --standalone patch   # 0.3.0 → 0.3.1
./scripts/release.sh --standalone minor   # 0.3.0 → 0.4.0
./scripts/release.sh --standalone major   # 0.3.0 → 1.0.0
```

The script preflights the isolated development interpreter and package support generator, bumps all three `plugin.json` manifests together, regenerates the support catalog/table, rewrites the CHANGELOG's `[Unreleased]` section under the new version, then commits the release outputs. It qualifies that exact commit before creating a local tag. It refuses to start if manifest versions disagree or the support projection is stale; set up the release virtual environment, run `make deps`, regenerate and commit as needed before releasing. `--dry-run` validates without changing files, commits or tags. See the [package release guide](documentation/guides/PACKAGE_RELEASE.md) for qualification commands, receipts, and native acceptance limits.

**Run the whole routing check once before each release**, on the commit you are about to release:

```bash
python3 scripts/routing_eval.py --all --standalone --budget-usd 6 --out /absolute/private/routing-all.jsonl
```

It is paid. Use the newest Claude Code, as somebody who installs it today has it; `--claude-bin` takes its path if another one comes first on your `PATH`, and the output names the version. Each sentence of `tests/fixtures/routing-matrix.yaml` goes three times to a Claude that has only this plugin, and passes when the expected skill is picked first at least twice; the two controls pass when at least twice none of its skills is picked. A miss is a finding: open an issue unless one is open for it, with the sentence, the expected skill and what was picked instead, and let whoever releases decide whether the release waits. Don't change the sentence or the expected skill to make it pass, and don't repeat the run for a better number.

**What a marketplace user receives.** The Claude Code marketplace entry (`.claude-plugin/marketplace.json`) names `{"source": "url", "url": "https://github.com/Claudfather/clauDNA.git"}` with no `ref` or `sha`, so it **tracks the default branch**: on a version bump a user fetches the head of the default branch at fetch time, not necessarily the exact commit that bumped the version. Package receipts bind release artifacts to a commit; they do not change this live catalog. Packaging emits a separate SHA-pinned Claude descriptor for owner review and promotion. Native installation and execution still require their own receipts. Cursor and Codex receive no guessed pin fields.

Contributors don't need to run this — just add your CHANGELOG entry and bump the version if applicable.

## Distribution

clauDNA ships to three hosts from one tree, and the manifests are not interchangeable.
The [generated support table and consumer lifecycle guide](documentation/guides/PACKAGE_SUPPORT.md)
derive inventory from these manifests and skill frontmatter. After changing those
inputs or a package version, run `python3 scripts/generate_package_support.py` and
commit its catalog/table updates. `make check-package-support` checks drift and is
part of `make check`; the generator's YAML dependency remains development-only.

| | Claude Code | Cursor | Codex |
|---|---|---|---|
| Manifest | `.claude-plugin/plugin.json` | `.cursor-plugin/plugin.json` | `.codex-plugin/plugin.json` |
| Marketplace manifest | `.claude-plugin/marketplace.json` (name `Claudfather`) | `.cursor-plugin/marketplace.json` (name `claudfather`) | `.agents/plugins/marketplace.json` (name `Claudfather`) |
| Components | `skills/`, `agents/`, `plugin-hooks/` | `skills/`, `agents/` — no hooks | Explicit skill list; store hooks + startup briefing; inert native agents |

These asymmetries are deliberate and gated by `scripts/validate-manifest.py`:

- **The marketplace names differ in case.** Claude Code's stays `Claudfather` because the documented install command is `/plugin install claudna@Claudfather`. Cursor's must be `claudfather` because Cursor's marketplace identifier grammar allows only lowercase alphanumerics and hyphens.
- **The Cursor manifest declares no hooks**, so the Claude Code shell hooks never fire in a Cursor-based environment. This is enforced two ways: the validator rejects a `hooks` field in the Cursor manifest, and it rejects a `hooks/hooks.json` at the repo root, which is where Cursor's folder discovery would find hooks with no manifest change to notice.
- **The Codex manifest explicitly selects its skill catalog**, preserving the Claude-only and source-checkout exclusions. Bundled role prompts use the read-and-dispatch procedure on hosts with verified same-host controls and role-specific evidence. The declared hooks include five store handlers and one startup briefing handler. Hook trust and execution are verified separately. The generated support table owns the current per-host counts.

### Submitting to the Cursor marketplace

The repo is kept submission-ready; `make check-manifest` covers the mechanical half of [Cursor's submission checklist](https://cursor.com/docs/reference/plugins). To submit or re-submit:

1. Run `make check` and confirm it is green.
2. Confirm the plugin loads in Cursor from a local copy at `~/.cursor/plugins/local/claudna` (**Developer: Reload Window**, then check **Customize** for the expected skills and agents, and for the absence of hooks).
3. Submit the repository URL at [cursor.com/marketplace/publish](https://cursor.com/marketplace/publish). Cursor reviews every plugin manually.

## Codex verification

`make routing-eval-codex` checks the deterministic catalog floor and is part of
`make check`. Explicit `--live` mode measures bounded `catalog_selection` choices
with isolated HOME/CODEX_HOME/work/tmp paths; see the runner's `--help`. The input is actual installed names, descriptions and invocation hints, with exact schema responses retained privately outside the public report. Prompt and schema define mode as the routing invocation suffix, preserving installed verbs/selector flags rather than an inferred semantic label. It does
not execute skills or prove native automatic routing. Keep `make routing-eval`
unchanged for Claude-only evaluation; do not run it in Codex-only verification.
Native skill-read/action, same-host fresh reviewer spawn/wait, and packaged startup
execution/context-delivery evidence are separate gates in the
[Codex workflow plan](documentation/planning/2026-10-16-codex-engineering-workflows.md).
Do not transfer desktop delegation proof to native CLI or mark the mixed-fleet
week complete from a local source/native canary.

## Delegate evaluation

Put new workflow eval runners in `scripts/harness/`. Run `make delegate-eval`
for the deterministic suite already covered by `make check`. It drives the
session-store hook, the public Delegate CLI, fixture provider executables and
settlement readback under a private home. The cases cover the two provider
directions, blocked Codex parent resolution, an incorrect answer after native
completion, timeout and cleanup.

For one live Codex-to-Claude consult, run the following in a **recorded Codex
parent** on the surface you are testing. If capture is missing, check the
installed SessionStart store hook in Codex. If Codex marks it modified or
untrusted, review and approve it in `/hooks`, then start a fresh session. The
workspace path must be absolute and new, with an existing parent directory.
The runner leaves that disposable Git workspace available for inspection.

```sh
python3 -B scripts/harness/delegate.py --workspace /absolute/private/new-delegate-fixture --deadline 60
```

This invokes the authenticated Claude CLI once at its native default unless
`--model` is supplied. Allow the calling process more time than the worker
deadline. The JSON report records parent resolution, worker outcome, an
independently checked file read and clean Git workspace, and the persisted
settlement and cleanup. The live probe exercises a read-only consult. Native
Claude `/simplify` expansion requires separate evidence.

## Storage ownership qualification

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

The five-PR storage stack landed on main through #477 and shipped in v0.35.0. Phase04
supplies native-session artifact defaults; native
identity/write acceptance gates release, with one smoke per materially
different identity-delivery mechanism. Static Markdown checks, executable fixtures, actual
native skill/publication execution and named external-consumer acceptance are
separate evidence. A fixture pass is not a complete package storage or cutover
verdict. Keep historical data in place. Readers must accept the new handoff/feed
protocol before writer cutover. A specific recovery artifact must read retained
new layout and write only under R, with native/consumer acceptance; otherwise an
approved forward-recovery plan is required. An arbitrary older package is not
qualified rollback. D6 requires a major release or an owner-approved exception,
and release/installation still need their own authorization. v0.35.0 was released
under an owner-approved D6 exception on 2026-11-14; native-host and external-consumer
acceptance were not run for it and stay in the owner queue.

## Code of Conduct

Be respectful, constructive, and assume good intent. We're building tools that make developers more productive — that mission extends to how we treat each other in issues and PRs.

## Questions?

Open an [issue](https://github.com/Claudfather/clauDNA/issues) — no question is too small.
