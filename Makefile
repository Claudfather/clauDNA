# Single source of truth for the clauDNA check-set (#303).
#
# The primary CI job runs `make check` with the pinned toolchain and
# event-specific validation settings. Separate CI jobs run packaged macOS
# qualification, runtime compatibility, the permissions hook's tests on
# stock macOS (`hook-macos`), and live Claudron integration.
# Define check commands in Makefile targets.
#
# Every tool is invoked as `python3 -m <tool>`, never by bare name. `make deps`
# has no writeable system site-packages on most hosts, so pip does a user
# install and the console scripts land in ~/.local/bin — which the stock
# ~/.profile adds to PATH only if it already exists at shell start. Going
# through the interpreter makes the check-set independent of that, and
# guarantees the tools resolve in the same interpreter they were installed for.
#
# One-time setup:    make deps
# Pre-push gate:     make check
# Label-gated runs:  PR_LABELS=full-validate make check
#                    (CI forwards PR labels via this env var; consumed
#                    by scripts/skill_checks.py)

.PHONY: routing-eval-codex delegate-eval check deps deps-runtime deps-eval deps-contract test-contract test-contract-floor test-runtime routing-eval check-skills check-integration check-agents check-manifest check-package-support check-changelog lint test test-package check-release package qualify-package qualify-release tag-release publish-release

# Native callers supply --session/--host when the host does not expose identity in the environment.
# Standalone CLI/CI explicitly passes STORAGE_OWNER_ARGS=--standalone. No fallback from missing native IDs.
STORAGE_OWNER_ARGS ?=

check: routing-eval-codex check-skills check-integration check-agents check-manifest check-package-support check-configuration check-referee check-changelog lint test

# Inert preparation only. Activation replaces --self-test with the exact
# verification recipe below. Neither recipe can contact a model.
.PHONY: check-referee referee-eval
check-referee:
	PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/referee_eval.py --self-test

referee-eval:
	PYTHONDONTWRITEBYTECODE=1 python3 -B scripts/referee_eval.py --verify tests/fixtures/referee/qualification.json

deps:
	python3 -m pip install -r requirements-dev.txt

check-skills:
	PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate-skills.py

check-integration:
	PYTHONDONTWRITEBYTECODE=1 python3 scripts/integration-test.py

check-agents:
	PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate-agents.py

check-manifest:
	PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate-manifest.py

check-package-support:
	PYTHONDONTWRITEBYTECODE=1 python3 scripts/generate_package_support.py --check

.PHONY: check-configuration
check-configuration:
	PYTHONDONTWRITEBYTECODE=1 python3 scripts/check_configuration.py

# Explicit refs prevent a dirty checkout or a moving branch from becoming an
# implicit release input. Outputs must be new directories owned by this run.
package:
	@test -n "$(PACKAGE_REF)" && test -n "$(PACKAGE_OUTPUT)" || { echo "PACKAGE_REF and PACKAGE_OUTPUT are required" >&2; exit 2; }
	PYTHONDONTWRITEBYTECODE=1 python3 scripts/package_release.py --ref "$(PACKAGE_REF)" --output "$(PACKAGE_OUTPUT)" $(STORAGE_OWNER_ARGS)

qualify-package:
	@test -n "$(PACKAGE_REF)" && test -n "$(PACKAGE_OUTPUT)" || { echo "PACKAGE_REF and PACKAGE_OUTPUT are required" >&2; exit 2; }
	PYTHONDONTWRITEBYTECODE=1 python3 scripts/package_release.py --ref "$(PACKAGE_REF)" --output "$(PACKAGE_OUTPUT)" --qualify $(STORAGE_OWNER_ARGS)

qualify-release:
	@test -n "$(RELEASE_REF)" && test -n "$(RELEASE_OUTPUT)" || { echo "RELEASE_REF and RELEASE_OUTPUT are required" >&2; exit 2; }
	PYTHONDONTWRITEBYTECODE=1 python3 scripts/release_candidate.py --ref "$(RELEASE_REF)" --output "$(RELEASE_OUTPUT)" $(STORAGE_OWNER_ARGS)

tag-release:
	@test -n "$(RELEASE_REF)" && test -n "$(RELEASE_OUTPUT)" || { echo "RELEASE_REF and RELEASE_OUTPUT are required" >&2; exit 2; }
	PYTHONDONTWRITEBYTECODE=1 python3 scripts/release_candidate.py --ref "$(RELEASE_REF)" --output "$(RELEASE_OUTPUT)" --tag $(STORAGE_OWNER_ARGS)

RELEASE_REMOTE ?= origin
publish-release:
	@test -n "$(RELEASE_REF)" && test -n "$(RELEASE_OUTPUT)" && test -n "$(RELEASE_REPO)" || { echo "RELEASE_REF, RELEASE_OUTPUT and RELEASE_REPO are required" >&2; exit 2; }
	PYTHONDONTWRITEBYTECODE=1 python3 scripts/release_candidate.py --ref "$(RELEASE_REF)" --output "$(RELEASE_OUTPUT)" --publish --remote "$(RELEASE_REMOTE)" --repo "$(RELEASE_REPO)" $(STORAGE_OWNER_ARGS)

check-changelog:
	bash scripts/check-changelog.sh

lint:
	PYTHONDONTWRITEBYTECODE=1 python3 -m ruff check --no-cache lib/ plugin-hooks/ scripts/ tests/

test:
	PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -p no:cacheprovider tests/

delegate-eval:
	PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -p no:cacheprovider -v tests/test_delegate_e2e.py

check-release:
	PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -p no:cacheprovider tests/test_release_candidate.py tests/test_referee_release.py tests/test_changelog.py tests/test_validate_manifest.py

test-package:
	PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -p no:cacheprovider tests/test_package_release.py

# The runtime floor: the session store, user-invoked helpers, and hook guards
# run under the user's own python3, which is 3.9 on stock macOS. CI runs these
# suites on 3.9 too; they also pass on newer Python, so this target works locally.
RUNTIME_TESTS = tests/test_delegation.py tests/test_delegate_e2e.py tests/test_session_store.py tests/test_session_store_hook.py tests/test_session_store_codex.py \
	tests/test_session_store_summarize.py tests/test_session_store_harvest.py tests/test_session_store_filing.py \
	tests/test_session_store_lineage.py tests/test_session_store_unclosed.py \
	tests/test_session_store_activity.py tests/test_session_store_readers.py tests/test_session_store_open.py \
	tests/test_session_store_unpublished.py \
	tests/test_session_store_export.py tests/test_session_store_digest.py \
	tests/test_session_store_ops.py \
	tests/test_session_store_health.py tests/test_session_continuity.py tests/test_handoff_publish.py \
	tests/test_package_doctor.py \
	tests/test_referee.py tests/test_referee_eval.py tests/test_referee_benchmark_fixtures.py \
	tests/test_referee_workflow.py \
	tests/test_redact.py tests/test_screen.py tests/test_runtime_layout.py tests/test_precompact_defer.py \
	tests/test_session_start_hook.py tests/test_scratch_paths.py tests/test_host_context_scoping.py \
	tests/test_auto_format_hook.py tests/test_notify_hook.py tests/test_pretooluse_permissions_hook.py \
	tests/test_permissions_hook_without_jq.py tests/test_hook_input_hardening.py tests/test_git_output_guard.py \
	tests/test_gh_guard_decide.py tests/test_gh_guard_dollar_quotes.py tests/test_gh_guard_r3_arity.py \
	tests/test_gh_guard_heredocs.py tests/test_gh_guard_limits.py tests/test_gh_guard_bash32_strings.py \
	tests/test_gh_guard_shell_lines.py tests/test_gh_guard_v2_additions.py tests/test_gh_guard_v3_additions.py \
	tests/test_gh_guard_v4_additions.py tests/test_gh_guard_wrapper_options.py \
	tests/test_crawl_page.py tests/test_resolve_memory_dir.py tests/test_skill_usefulness.py tests/test_env_from_file.py \
	tests/test_claudron_contract.py tests/test_claudna_root_resolution.py tests/test_worktree_prune.py \
	tests/test_pretooluse_permissions_json.py tests/test_delivery_workflow.py tests/test_github_activity_crawl.py \
	tests/test_host_portability.py tests/test_check_provenance.py

deps-runtime:
	python3 -m pip install -r requirements-runtime-test.txt

test-runtime:
	@python3 -c 'import sys; print(sys.version)'
	@/bin/bash --version
	PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -p no:cacheprovider $(RUNTIME_TESTS)

# The contract leg: clauDNA's Claudron door and harvest against the real engine,
# at the release contracts/claudron.ref names (tests/test_claudron_live.py).
# `make check` never needs an engine: it checks clauDNA's mirrors against the
# vendored copy, contracts/claudron.json (tests/test_claudron_contract.py).
# Claudron's CI runs the same live suite with CLAUDNA_CONTRACT=compat against
# every Claudron change. A new release arrives as a PR from the claudron-release
# workflow; by hand, install it and run scripts/sync_claudron_contract.py --ref <tag>.
CLAUDRON_REF = $(shell cat contracts/claudron.ref)
deps-contract:
	python3 -m pip install -r requirements-dev.txt "claudron @ git+https://github.com/Claudfather/Claudron.git@$(CLAUDRON_REF)"

test-contract:
	CLAUDNA_CONTRACT=exact PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -p no:cacheprovider tests/test_claudron_live.py

# The floor leg: harvest against an engine older than memory homes, one per
# code path it keeps for them. CI installs each (make deps-contract
# CLAUDRON_REF=<tag>) and runs this; the tags are CLAUDRON_FLOOR_REFS, down to
# the oldest the skills declare (`requires: claudron>=0.2`).
CLAUDRON_FLOOR_REFS = v0.2.0 v0.6.1 v0.7.0 v0.7.1
test-contract-floor:
	CLAUDNA_CONTRACT=floor PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -p no:cacheprovider tests/test_claudron_live.py

# Live routing evals (scripts/routing_eval.py): paid, so not in `make check`.
# The Claude Code CI evals on is pinned: an upgrade can change the picker or the
# built-in skills it competes with. Raise it on purpose, with an eval run.
# deps-eval is for CI: it replaces the global `claude`. Locally, run
# `make routing-eval` with the Claude Code you have.
CLAUDE_CODE_VERSION = 2.1.287
deps-eval:
	npm install -g @anthropic-ai/claude-code@$(CLAUDE_CODE_VERSION)

ROUTING_EVAL_ARGS ?=
routing-eval:
	PYTHONDONTWRITEBYTECODE=1 python3 scripts/routing_eval.py $(ROUTING_EVAL_ARGS) $(STORAGE_OWNER_ARGS)

# Codex catalog-choice floor is deterministic. --live explicitly opts into inference.
ROUTING_CODEX_ARGS ?=
routing-eval-codex:
	PYTHONDONTWRITEBYTECODE=1 python3 scripts/routing_eval_codex.py $(ROUTING_CODEX_ARGS) $(STORAGE_OWNER_ARGS)
