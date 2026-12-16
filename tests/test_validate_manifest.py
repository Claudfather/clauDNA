"""Tests for the manifest gate (scripts/validate-manifest.py).

The gate guards three manifests that are *not* interchangeable. Claude Code
reads .claude-plugin/ and wires the shell hooks; Cursor reads .cursor-plugin/
and deliberately wires none; Codex reads .codex-plugin/ and wires only the
session-store hooks, with inert skill/agent paths. Several rules therefore
apply to one host only — most visibly the marketplace name, which stays
`Claudfather` for Claude Code (the documented install command depends on that
casing) and must be `claudfather` for Cursor (whose identifier grammar admits
only lowercase alphanumerics and hyphens).

Every check is driven through the real script as a subprocess, against a
synthetic repo root seeded with the *shipped* manifests. Two consequences,
both deliberate: the baseline case fails if the real manifests stop passing,
and the module-level `errors` list cannot leak between cases the way it would
if the functions were imported and called in-process.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "validate-manifest.py"


def build_repo(tmp_path: Path) -> Path:
    """Seed a synthetic repo root that mirrors the shipped layout.

    Only what the manifests declare needs to exist, so the component
    directories are empty — skill and agent *content* is the business of
    validate-skills.py and validate-agents.py, not this gate.
    """
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    shutil.copy2(SCRIPT, root / "scripts" / "validate-manifest.py")
    # Include the scope checks and their discovery/parsing dependencies so the
    # staged subprocess resolves the same modules as the real manifest gate.
    for module in ("check_cursor_scope.py", "check_codex_scope.py", "plugin_scope.py", "version_grammar.py",
                   "skill_checks.py", "skill_discovery.py", "skill_frontmatter.py"):
        shutil.copy2(REPO_ROOT / "scripts" / module, root / "scripts" / module)

    for manifest_dir in (".claude-plugin", ".cursor-plugin"):
        (root / manifest_dir).mkdir()
        for name in ("plugin.json", "marketplace.json"):
            shutil.copy2(REPO_ROOT / manifest_dir / name, root / manifest_dir / name)

    (root / ".codex-plugin/store-only").mkdir(parents=True)
    (root / ".codex-plugin/store-only/.gitkeep").write_text("")
    shutil.copy2(REPO_ROOT / ".codex-plugin/plugin.json", root / ".codex-plugin/plugin.json")
    (root / ".agents/plugins").mkdir(parents=True)
    shutil.copy2(REPO_ROOT / ".agents/plugins/marketplace.json", root / ".agents/plugins/marketplace.json")
    (root / "skills").mkdir()
    # A cursor manifest may declare skills as an explicit list of individual
    # directories rather than one directory string (#340); each entry then
    # needs to exist for validate_declared_path()'s existence check. Mirror
    # whatever the REAL manifest currently declares, rather than hardcoding
    # a list that goes stale the next time a skill is added or removed.
    real_cursor_skills = json.loads((REPO_ROOT / CURSOR).read_text()).get("skills")
    if isinstance(real_cursor_skills, list):
        for entry in real_cursor_skills:
            # Path(...) already normalizes a leading "./" on join -- lstrip("./")
            # strips characters, not a prefix, and repeats the #344 fix this
            # fixture exists to guard (harmless today, since every real entry
            # starts with "./skills/", but the fixture should match the fix).
            (root / entry).mkdir(parents=True, exist_ok=True)
    for directory in (REPO_ROOT / "skills").iterdir():
        if (directory / "SKILL.md").is_file():
            (root / "skills" / directory.name).mkdir(exist_ok=True)
            shutil.copy2(directory / "SKILL.md", root / "skills" / directory.name / "SKILL.md")
    (root / "agents").mkdir()
    (root / "assets").mkdir()
    (root / "assets" / "logo.svg").write_text("<svg />\n")
    (root / "plugin-hooks").mkdir()
    (root / "plugin-hooks" / "hooks.json").write_text("{}\n")
    shutil.copy2(REPO_ROOT / "plugin-hooks/codex-hooks.json", root / "plugin-hooks/codex-hooks.json")
    return root


def run_gate(root: Path) -> tuple[int, str]:
    result = subprocess.run(
        [sys.executable, "scripts/validate-manifest.py"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    return result.returncode, result.stdout + result.stderr


def patch(root: Path, manifest: str, key: str, value: object) -> None:
    """Set (or, with value=None, delete) one top-level manifest field."""
    path = root / manifest
    data = json.loads(path.read_text())
    if value is None:
        data.pop(key, None)
    else:
        data[key] = value
    path.write_text(json.dumps(data, indent=2) + "\n")


CURSOR = ".cursor-plugin/plugin.json"
CURSOR_MARKET = ".cursor-plugin/marketplace.json"
CLAUDE = ".claude-plugin/plugin.json"
CLAUDE_MARKET = ".claude-plugin/marketplace.json"


# --- baseline ---


def test_shipped_manifests_pass(tmp_path):
    """The positive control. Every negative case below depends on it."""
    root = build_repo(tmp_path)
    code, output = run_gate(root)
    assert code == 0, output
    assert "PASSED" in output


# --- name grammar ---


def test_cursor_marketplace_name_must_be_lowercase(tmp_path):
    root = build_repo(tmp_path)
    patch(root, CURSOR_MARKET, "name", "Claudfather")
    code, output = run_gate(root)
    assert code != 0
    assert "not lowercase kebab-case" in output


def test_claude_marketplace_name_may_stay_capitalized(tmp_path):
    """Scoping guard: /plugin install claudna@Claudfather depends on the case.

    The shipped Claude manifest is already named `Claudfather`, so the
    baseline covers this — but only by accident of the current value. Setting
    it explicitly keeps the guard honest if that value ever changes.
    """
    root = build_repo(tmp_path)
    patch(root, CLAUDE_MARKET, "name", "Claudfather")
    code, output = run_gate(root)
    assert code == 0, output


def test_plugin_name_must_be_kebab_case(tmp_path):
    root = build_repo(tmp_path)
    patch(root, CURSOR, "name", "clauDNA")
    code, output = run_gate(root)
    assert code != 0
    assert "is not lowercase kebab-case" in output


def test_duplicate_plugin_names_rejected(tmp_path):
    root = build_repo(tmp_path)
    entry = {"name": "claudna", "source": "."}
    patch(root, CURSOR_MARKET, "plugins", [entry, dict(entry)])
    code, output = run_gate(root)
    assert code != 0
    assert "duplicate plugin name" in output


def test_marketplace_owner_name_required(tmp_path):
    root = build_repo(tmp_path)
    patch(root, CURSOR_MARKET, "owner", {})
    code, output = run_gate(root)
    assert code != 0
    assert "owner.name" in output


# --- logo ---


def test_cursor_logo_required(tmp_path):
    root = build_repo(tmp_path)
    patch(root, CURSOR, "logo", None)
    code, output = run_gate(root)
    assert code != 0
    assert "no 'logo' field" in output


def test_cursor_logo_must_be_committed_not_a_url(tmp_path):
    root = build_repo(tmp_path)
    patch(root, CURSOR, "logo", "https://example.com/logo.svg")
    code, output = run_gate(root)
    assert code != 0
    assert "is a URL" in output


def test_cursor_logo_must_exist(tmp_path):
    root = build_repo(tmp_path)
    patch(root, CURSOR, "logo", "assets/missing.svg")
    code, output = run_gate(root)
    assert code != 0
    assert "does not exist" in output


# --- path safety ---


def test_declared_path_may_not_escape_the_plugin_root(tmp_path):
    """resolve_component_path()'s lstrip("./") turns '../x' into 'x'.

    That is str.lstrip over a character set, so a traversal check applied to
    the resolved path would see an ordinary relative path. This fails only if
    the check runs on the raw manifest string.
    """
    root = build_repo(tmp_path)
    (tmp_path / "skills").mkdir()  # make the escaped target real
    patch(root, CURSOR, "skills", "../skills")
    code, output = run_gate(root)
    assert code != 0
    assert "must be relative with no '..'" in output


def test_declared_path_may_not_be_absolute(tmp_path):
    root = build_repo(tmp_path)
    patch(root, CURSOR, "skills", "/etc")
    code, output = run_gate(root)
    assert code != 0
    assert "must be relative with no '..'" in output


# --- dot-leading path resolution (#344) ---
#
# resolve_component_path() used to lstrip("./") -- stripping *characters*,
# not a prefix -- so a declared ".agents/skills" silently resolved to the
# SAME Path as the undotted "agents/skills". Reverting the fix (restoring
# lstrip("./")) keeps the rest of this suite green: nothing else pinned it.
# Both tests below use the "agents" component field rather than "skills",
# deliberately -- "skills" also runs through the cursor-scope gate (#340),
# which would coincidentally reject a directory with no SKILL.md before
# resolve_component_path()'s own existence check ever ran, and these two
# tests exist to isolate that one function (#344, otis's review of PR #346,
# issuecomment-5888490329).


def test_a_dot_leading_path_is_not_resolved_to_its_undotted_lookalike(tmp_path):
    """The dangerous direction: a declared path that does not exist passes,
    because its undotted lookalike does."""
    root = build_repo(tmp_path)
    (root / "agents" / "skills").mkdir(parents=True)  # what lstrip("./") would resolve to
    patch(root, CURSOR, "agents", ".agents/skills")  # declared, and absent
    code, output = run_gate(root)
    assert code != 0
    assert "'.agents/skills' does not exist" in output


def test_a_dot_leading_path_that_exists_passes(tmp_path):
    """The mirror case: a real dot-leading path must still pass."""
    root = build_repo(tmp_path)
    (root / ".agents" / "skills").mkdir(parents=True)
    patch(root, CURSOR, "agents", ".agents/skills")
    code, output = run_gate(root)
    assert code == 0, output


def test_component_path_accepts_a_list(tmp_path):
    """Generic component lists validate every path independently of skill scope."""
    root = build_repo(tmp_path)
    patch(root, CURSOR, "agents", ["./agents/"])
    code, output = run_gate(root)
    assert code == 0, output

    patch(root, CURSOR, "agents", ["./agents/", "./ghost/"])
    code, output = run_gate(root)
    assert code != 0
    assert "./ghost/" in output


def test_marketplace_source_must_resolve_to_a_manifest(tmp_path):
    root = build_repo(tmp_path)
    patch(root, CURSOR_MARKET, "plugins", [{"name": "claudna", "source": "nowhere"}])
    code, output = run_gate(root)
    assert code != 0
    assert "no .cursor-plugin/plugin.json" in output


# --- hooks stay out of Cursor ---


def test_cursor_manifest_may_not_declare_hooks(tmp_path):
    root = build_repo(tmp_path)
    patch(root, CURSOR, "hooks", "./plugin-hooks/hooks.json")
    code, output = run_gate(root)
    assert code != 0
    assert "deliberately hook-free" in output


def test_stray_hooks_directory_is_rejected(tmp_path):
    """Cursor discovers hooks at hooks/hooks.json by folder convention.

    This is the invisible half: the directory alone wires the Claude Code
    shell hooks into Cursor sessions, with no manifest diff to review.
    """
    root = build_repo(tmp_path)
    (root / "hooks").mkdir()
    (root / "hooks" / "hooks.json").write_text("{}\n")
    code, output = run_gate(root)
    assert code != 0
    assert "Cursor discovers hooks" in output


def test_claude_manifest_still_requires_hooks(tmp_path):
    """The mirror of the rule above — Claude Code is where the hooks belong."""
    root = build_repo(tmp_path)
    patch(root, CLAUDE, "hooks", None)
    code, output = run_gate(root)
    assert code != 0
    assert "no 'hooks' field" in output


# --- version sync (the release.sh failure mode) ---


def test_version_mismatch_between_manifests_is_rejected(tmp_path):
    """release.sh bumped only .claude-plugin/ and would have tripped this."""
    root = build_repo(tmp_path)
    patch(root, CLAUDE, "version", "0.99.0")
    code, output = run_gate(root)
    assert code != 0
    assert "version mismatch" in output


def test_non_semver_version_is_rejected(tmp_path):
    root = build_repo(tmp_path)
    patch(root, CLAUDE, "version", "0.19")
    patch(root, CURSOR, "version", "0.19")
    code, output = run_gate(root)
    assert code != 0
    assert "not valid semver" in output


@pytest.mark.parametrize("version", [
    "1.2.3\n", "١.٢.٣", "1.2.3-rc1", "", None, False, 0, [], {},
])
def test_non_numeric_or_non_ascii_release_version_is_rejected(version, tmp_path):
    root = build_repo(tmp_path)
    for manifest in (CLAUDE, CURSOR, ".codex-plugin/plugin.json"):
        patch(root, manifest, "version", version)

    code, output = run_gate(root)

    assert code != 0
    assert "not valid semver" in output
    assert "Traceback" not in output


def test_leading_zero_numeric_release_version_remains_valid(tmp_path):
    root = build_repo(tmp_path)
    for manifest in (CLAUDE, CURSOR, ".codex-plugin/plugin.json"):
        patch(root, manifest, "version", "01.2.3")

    code, output = run_gate(root)

    assert code == 0, output


# --- cursor-scope gate wiring (#344 -- #343 shipped the gate; nothing pinned
# that validate-manifest.py actually calls it) ---


def build_repo_with_restricted_skill(tmp_path: Path) -> tuple[Path, str]:
    """build_repo(), plus a real SKILL.md on one already-listed Cursor skill,
    marking it host-restricted -- reproducing #340's exact failure mode: a
    skill that cannot run on Cursor, shipped to Cursor anyway.

    build_repo()'s skill directories are deliberately empty (skill *content*
    is validate-skills.py's business, not this gate's -- see its docstring).
    This writes just enough frontmatter for check_cursor_scope.run_check() to
    read, without needing to satisfy validate-skills.py's own contract (a
    different script, not exercised by validate-manifest.py or this test).
    """
    root = build_repo(tmp_path)
    real_cursor_skills = json.loads((REPO_ROOT / CURSOR).read_text()).get("skills")
    assert isinstance(real_cursor_skills, list) and real_cursor_skills, (
        "the real Cursor manifest must be a non-empty explicit list for this "
        "fixture to mark one entry -- if it ever reverts to directory "
        "discovery, this fixture needs a different way to pick a skill"
    )
    marked = Path(real_cursor_skills[0]).name
    skill_md = root / "skills" / marked / "SKILL.md"
    skill_md.write_text(f"---\nname: {marked}\ndescription: fixture\nhosts: [claude-code]\n---\nfixture body\n")
    return root, marked


def test_cursor_manifest_shipping_a_restricted_skill_is_rejected(tmp_path):
    """Pins the wiring #343 left unpinned (#344, ravi's review of #343,
    issuecomment-5883111726). If validate-manifest.py's call to
    run_cursor_scope_check were removed, or its errors were printed instead
    of passed to error(), this is the only test in the suite that would
    notice: make check also catches manifest drift through
    test_cursor_scope.py's test_real_repo_passes_clean, which calls run_check
    directly. Direct `make check-manifest` and staged package validation must
    still reject a restricted skill without relying on the pytest backstop.
    """
    root, marked = build_repo_with_restricted_skill(tmp_path)
    code, output = run_gate(root)
    assert code != 0
    assert marked in output
    assert "#340" in output


def test_codex_version_mismatch_is_rejected(tmp_path):
    root = build_repo(tmp_path)
    patch(root, ".codex-plugin/plugin.json", "version", "0.99.0")
    code, output = run_gate(root)
    assert code != 0
    assert "version mismatch" in output


def test_codex_skill_directory_discovery_is_rejected(tmp_path):
    root = build_repo(tmp_path)
    patch(root, ".codex-plugin/plugin.json", "skills", "./skills")
    code, output = run_gate(root)
    assert code != 0
    assert "explicit nonempty" in output


def test_codex_unsupported_hook_is_rejected(tmp_path):
    root = build_repo(tmp_path)
    hooks = root / "plugin-hooks/codex-hooks.json"
    doc = json.loads(hooks.read_text())
    doc["hooks"]["PostToolUseFailure"] = doc["hooks"]["PostToolUse"]
    hooks.write_text(json.dumps(doc))
    code, output = run_gate(root)
    assert code != 0
    assert "unmeasured" in output


def test_codex_empty_arrays_do_not_accidentally_allow_default_discovery(tmp_path):
    root = build_repo(tmp_path)
    for component in ("skills", "agents"):
        patch(root, ".codex-plugin/plugin.json", component, [])
    code, output = run_gate(root)
    assert code != 0
    assert "explicit nonempty" in output


def test_codex_inert_component_directory_cannot_grow_content(tmp_path):
    root = build_repo(tmp_path)
    (root / ".codex-plugin/store-only/SKILL.md").write_text("unexpected skill")
    code, output = run_gate(root)
    assert code != 0
    assert "inert .gitkeep" in output


@pytest.mark.parametrize("qualification_passes", [True, False])
def test_release_bumps_all_three_manifests_together(tmp_path, qualification_passes, maintainer_toolchain):
    from test_release_candidate import fixture_targets

    root = build_repo(tmp_path)
    fixture_targets(root)
    if not qualification_passes:
        (root / "scripts/fixture_check.py").write_text("raise SystemExit('fixture source check failed')\n")
    catalog_path = "lib/claudna/package_support/catalog.json"
    guide_path = "documentation/guides/PACKAGE_SUPPORT.md"
    for directory in ("skills", "plugin-hooks", "agents", "lib/claudna"):
        shutil.copytree(REPO_ROOT / directory, root / directory, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    helpers = [path for path in json.loads((REPO_ROOT / catalog_path).read_text())["sources"]
               if path.startswith("scripts/")]
    for relative in ("scripts/release.sh", "scripts/generate_package_support.py", *helpers,
                     "lib/claudna/package_support/catalog.py",
                     "lib/claudna/package_support/host-policy.json", catalog_path, guide_path,
                     "plugin-hooks/hooks.json"):
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / relative, destination)
    (root / "CHANGELOG.md").write_text("# Changelog\n\n## [Unreleased]\n\n### Added\n- Fixture release.\n")
    for args in (["init", "-q"], ["config", "user.name", "Fixture"],
                 ["config", "user.email", "fixture@example.invalid"], ["add", "."],
                 ["commit", "-qm", "fixture"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    original_head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root)
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", original_head.decode().strip()],
                   cwd=root, check=True)
    private_home = tmp_path / "release-home"
    private_home.mkdir(mode=0o700)
    # release.sh honors RELEASE_OUTPUT: a release that runs this suite must not hand its own to the synthetic one.
    env = {key: value for key, value in os.environ.items() if not key.startswith("RELEASE_")}
    env["HOME"] = str(private_home.resolve())
    state_root = (tmp_path / "release-state").resolve()
    assert state_root.is_absolute() and state_root.is_relative_to(tmp_path.resolve())
    env["CLAUDNA_STATE_DIR"] = str(state_root)
    result = subprocess.run(["bash", "scripts/release.sh", "--dry-run", "patch"],
                            cwd=root, env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root) == original_head
    assert subprocess.check_output(["git", "status", "--porcelain"], cwd=root) == b""
    assert subprocess.check_output(["git", "tag"], cwd=root) == b""
    assert not state_root.exists()
    result = subprocess.run(["bash", "scripts/release.sh", "--standalone", "patch"],
                            cwd=root, env=env, text=True, capture_output=True)
    if qualification_passes:
        assert result.returncode == 0, result.stdout + result.stderr
    else:
        assert result.returncode != 0 and "qualification failed" in result.stderr
    versions = [json.loads((root / component / "plugin.json").read_text())["version"]
                for component in (".claude-plugin", ".cursor-plugin", ".codex-plugin")]
    assert len(set(versions)) == 1 and versions[0] != json.loads((REPO_ROOT / CLAUDE).read_text())["version"]
    # Inspect the release commit itself: generated outputs must travel with the
    # version bump, and their hashes must bind to the committed inputs.
    catalog = json.loads(subprocess.check_output(["git", "show", f"HEAD:{catalog_path}"], cwd=root))
    assert catalog["package_version"] == versions[0]
    for relative, expected_hash in catalog["sources"].items():
        committed = subprocess.check_output(["git", "show", f"HEAD:{relative}"], cwd=root)
        assert hashlib.sha256(committed).hexdigest() == expected_hash, relative
    guide = subprocess.check_output(["git", "show", f"HEAD:{guide_path}"], cwd=root).decode()
    assert f"Source package version: **{versions[0]}**" in guide
    if qualification_passes:
        assert subprocess.check_output(["git", "rev-parse", f"v{versions[0]}^{{commit}}"], cwd=root) == (
            subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root)
        )
    else:
        assert subprocess.check_output(["git", "tag"], cwd=root) == b""
        assert subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root) != original_head
    assert subprocess.check_output(["git", "status", "--porcelain"], cwd=root) == b""


def test_codex_marketplace_uses_native_source_grammar(tmp_path):
    root = build_repo(tmp_path)
    path = root / ".agents/plugins/marketplace.json"
    doc = json.loads(path.read_text())
    doc["plugins"][0]["source"] = {"source": "github", "repo": "Claudfather/clauDNA"}
    path.write_text(json.dumps(doc))
    code, output = run_gate(root)
    assert code != 0
    assert "measured local source grammar" in output


@pytest.mark.parametrize("field,value", [
    ("timeout", 600),
    ("command", '\"${PLUGIN_ROOT}/plugin-hooks/session-start.sh\" --host claude'),
])
def test_codex_startup_timeout_and_host_are_exact(tmp_path, field, value):
    root = build_repo(tmp_path)
    path = root / "plugin-hooks/codex-hooks.json"
    doc = json.loads(path.read_text())
    doc["hooks"]["SessionStart"][1]["hooks"][0][field] = value
    path.write_text(json.dumps(doc))
    code, output = run_gate(root)
    assert code != 0
    assert "startup-only briefing contract" in output


def test_codex_store_handler_cannot_be_displaced_by_briefing(tmp_path):
    root = build_repo(tmp_path)
    path = root / "plugin-hooks/codex-hooks.json"
    doc = json.loads(path.read_text())
    del doc["hooks"]["SessionStart"][0]
    path.write_text(json.dumps(doc))
    code, output = run_gate(root)
    assert code != 0
    assert "startup-only briefing contract" in output
