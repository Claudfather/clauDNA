# AGENTS.md

## Cursor Cloud specific instructions

clauDNA is a plugin pack (markdown skills/agents + shell hooks) shipped to Claude Code via the `Claudfather` marketplace to Cursor via `.cursor-plugin/`, and to Codex via `.codex-plugin/` (explicit curated skills, store hooks and startup briefing; no native agent registration). Current per-host counts are derived in [PACKAGE_SUPPORT.md](documentation/guides/PACKAGE_SUPPORT.md). There is **no long-running server or web app** to start — the "application" is the plugin, whose runtime pieces are the shell hooks in `plugin-hooks/`. The development gate is the Python validator/test toolchain.

`.cursor/environment.json` declares one `install` step, `./.cursor/install.sh`, which runs `make deps` to install the pinned toolchain from `requirements-dev.txt`. **A fresh agent should already be able to run `make check`** — no `start` command and no services, because there is nothing to serve. If `ruff` or `pytest` is missing, the install step did not run (check `/tmp/cursor/async-install/install-user.log`); run `make deps` yourself and carry on.

### Dev toolchain and the one check-set

- `make check` defines the primary CI check-set in the `Makefile`. The primary job in `.github/workflows/ci.yml` uses Python 3.12 and forwards PR labels and main-push full validation. Separate jobs qualify the macOS package, run the Python 3.9 runtime suite on Linux and macOS (with Bash 3.2 on macOS), and exercise the pinned and older Claudron releases. Define check commands in Makefile targets.
- The check-set runs the deterministic `routing-eval-codex` floor, then: `validate-skills.py`, `integration-test.py`, `validate-agents.py`, `validate-manifest.py`, `generate_package_support.py --check`, `check-changelog.sh`, `python3 -m ruff check lib/ scripts/ tests/`, and `python3 -m pytest tests/`.
- `integration-test.py` emits non-fatal warnings (e.g. "missing `## Procedure` heading"); these are expected and do not fail the run. It ends with `OK: N skills passed`.
- Individual targets exist if you want to scope a run: `make lint`, `make test`, `make check-skills`, `make check-agents`, `make check-manifest`, `make check-changelog`.

### Non-obvious gotchas

- **The check-set never invokes a tool by bare name, and it must stay that way.** `make deps` has no writeable system site-packages here, so pip does a user install and the `ruff`/`pytest` console scripts land in `~/.local/bin` — which the stock `~/.profile` adds to PATH only `if [ -d ... ]`, evaluated per login shell. On a VM where that directory has never existed, the first shell drops it, so a bare `ruff` is not found no matter which shell you use. Every target therefore goes through `python3 -m <tool>`, which needs no PATH entry and resolves in the same interpreter the tools were installed for. `./.cursor/install.sh` additionally creates `~/.local/bin` before installing into it, so later login shells do pick it up and a bare `ruff` works interactively too.
- Toolchain versions in `requirements-dev.txt` are pinned deliberately (a new `ruff` release can turn CI red). Bump only in a dedicated change.
- `check-changelog.sh` diffs against `origin/main`. On a branch it requires new meaningful `[Unreleased]` content in `CHANGELOG.md`, or notes for a bumped manifest version; on `main` with no diff it no-ops (`HEAD == origin/main; nothing to gate`). If a validation-only branch fails this gate, add a `CHANGELOG.md` entry.
- Hooks are plain executables that read a JSON event on stdin. To exercise one directly (no Claude Code needed), pipe an event in, e.g.:
  `echo '{"tool_name":"Bash","tool_input":{"command":"git status && ls -la"}}' | bash plugin-hooks/pretooluse-permissions.sh`
- `pretooluse-permissions.sh` reads its allow patterns with `jq`. Without `jq`, or when that read fails, it reads the command with `python3` (from the event text when `python3` is absent or cannot read it), still runs its guards, and approves nothing. It emits an `allow` decision, falls through, or emits a `deny` for the gh read-guard shapes (a granted `gh` read that would read the environment or reach a host other than github.com) and for a `git` output flag the guard reads (`--output` on any verb, or `-o` on `diff`, `log`, `show`, `format-patch`, `archive` and `bundle`), both decided by `plugin-hooks/gh-guard-decide.py`. A command that matched either guard's trigger but the guard could not check — its decider errored, returned an unknown exit code, `python3` is absent, or `python3` could not read the command — is also denied, not left to the allow patterns.
- This repo is the source of truth for the plugin. Do not edit the installed plugin cache under `~/.claude/plugins/cache/...`; make changes here and (for releases) bump `version` in **all three** `.claude-plugin/plugin.json`, `.cursor-plugin/plugin.json` and `.codex-plugin/plugin.json` — `scripts/release.sh` updates all three, and `make check-manifest` fails if they disagree.

## Codex source work

Read CLAUDE.md, applicable nested instructions and `skills/_shared/codex-tools.md`. Use actual exposed controls; bundled roles require complete filled prompts and real same-host spawn/wait. Global user settings/auth/plugins are not implementation targets. Preserve manifest-selected scope and Codex hook handlers; the generated support table derives their counts. Run fresh checks in isolated exports with private HOME/TMP; preserve baseline failures separately.
