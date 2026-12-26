"""Unit tests for validate-promotion-package.py.

Tests boundary conditions for each validation check using the fixtures
in tests/fixtures/.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest


# Add scripts/ to path so skill_checks is importable
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

# Import the hyphenated module via importlib
_spec = importlib.util.spec_from_file_location(
    "validate_promotion_package",
    REPO_ROOT / "scripts" / "validate-promotion-package.py",
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

TELEMETRY_THRESHOLDS = _mod.TELEMETRY_THRESHOLDS
run_validation = _mod.run_validation
validate_battle_history = _mod.validate_battle_history
validate_content_hash = _mod.validate_content_hash
validate_criteria_thresholds = _mod.validate_criteria_thresholds
validate_manifest_structure = _mod.validate_manifest_structure
validate_name_collision = _mod.validate_name_collision
validate_skill_content = _mod.validate_skill_content
validate_telemetry_summary = _mod.validate_telemetry_summary

FIXTURES = REPO_ROOT / "tests" / "fixtures"
VALID_PKG = FIXTURES / "valid-package"
FAILING_PKG = FIXTURES / "failing-package"
VALIDATOR = REPO_ROOT / "scripts" / "validate-promotion-package.py"


# --- Helpers ---


def load_manifest(pkg_dir: Path) -> dict:
    return json.loads((pkg_dir / "manifest.json").read_text())


def make_temp_package(base_pkg: Path) -> Path:
    """Copy a fixture package to a temp dir for mutation tests."""
    tmp = Path(tempfile.mkdtemp())
    dst = tmp / "pkg"
    shutil.copytree(base_pkg, dst)
    return dst


def replace_evidence_number(package: Path, filename: str, value: str) -> None:
    source, replacement = {
        "manifest.json": ('"success_rate": 0.92', f'"success_rate": {value}'),
        "battle-history.json": ('"elo_after": 1487', f'"elo_after": {value}'),
        "telemetry-summary.json": ('"success_rate": 0.92', f'"success_rate": {value}'),
    }[filename]
    path = package / filename
    content = path.read_text()
    assert content.count(source) == 1
    path.write_text(content.replace(source, replacement, 1))


# --- Valid package (all checks should pass) ---


class TestValidPackage:
    def test_all_checks_pass(self):
        results = run_validation(VALID_PKG)
        failures = [r for r in results if not r.passed]
        assert failures == [], f"Unexpected failures: {[r.to_dict() for r in failures]}"

    def test_exit_code_zero(self):
        results = run_validation(VALID_PKG)
        assert all(r.passed for r in results)


# --- Failing package (multiple checks should fail) ---


class TestFailingPackage:
    def test_has_failures(self):
        results = run_validation(FAILING_PKG)
        assert not all(r.passed for r in results)

    def test_criteria_fail(self):
        results = run_validation(FAILING_PKG)
        criteria = next(r for r in results if r.name == "criteria_thresholds")
        assert not criteria.passed
        # ELO, battles, win_rate, confidence, telemetry should all fail
        assert len(criteria.errors) >= 5

    def test_content_hash_fails(self):
        results = run_validation(FAILING_PKG)
        hash_check = next(r for r in results if r.name == "content_hash")
        assert not hash_check.passed

    def test_skill_contract_fails(self):
        results = run_validation(FAILING_PKG)
        skill_check = next(r for r in results if r.name == "skill_contract")
        assert not skill_check.passed
        # description too short + body too short
        error_text = " ".join(skill_check.errors)
        assert "too short" in error_text


# --- Manifest structure ---


class TestManifestStructure:
    def test_missing_sections(self):
        result = validate_manifest_structure({})
        assert not result.passed
        # At minimum, all 5 top-level keys should be reported missing
        top_level_errors = [e for e in result.errors if "top-level key" in e]
        assert len(top_level_errors) == 5

    def test_bad_datetime(self):
        manifest = load_manifest(VALID_PKG)
        manifest["promotion"]["promoted_at"] = "not-a-date"
        result = validate_manifest_structure(manifest)
        assert not result.passed
        assert any("ISO datetime" in e for e in result.errors)

    def test_missing_skill_fields(self):
        manifest = load_manifest(VALID_PKG)
        del manifest["skill"]["content_hash"]
        result = validate_manifest_structure(manifest)
        assert not result.passed
        assert any("content_hash" in e for e in result.errors)

    def test_missing_category_fields(self):
        manifest = load_manifest(VALID_PKG)
        del manifest["skill"]["category"]["domain"]
        result = validate_manifest_structure(manifest)
        assert not result.passed

    def test_bad_hash_prefix(self):
        manifest = load_manifest(VALID_PKG)
        manifest["skill"]["content_hash"] = "md5:abc123"
        result = validate_manifest_structure(manifest)
        assert not result.passed
        assert any("sha256:" in e for e in result.errors)


# --- Content hash ---


class TestContentHash:
    def test_valid_hash(self):
        manifest = load_manifest(VALID_PKG)
        result = validate_content_hash(manifest, VALID_PKG / "SKILL.md")
        assert result.passed

    def test_hash_mismatch(self):
        manifest = load_manifest(VALID_PKG)
        manifest["skill"]["content_hash"] = (
            "sha256:0000000000000000000000000000000000000000000000000000000000000000"
        )
        result = validate_content_hash(manifest, VALID_PKG / "SKILL.md")
        assert not result.passed
        assert any("mismatch" in e for e in result.errors)

    def test_missing_hash(self):
        result = validate_content_hash({"skill": {}}, VALID_PKG / "SKILL.md")
        assert not result.passed

    def test_bad_prefix(self):
        result = validate_content_hash(
            {"skill": {"content_hash": "md5:abc"}},
            VALID_PKG / "SKILL.md",
        )
        assert not result.passed


# --- Criteria thresholds ---


class TestCriteriaThresholds:
    @pytest.mark.parametrize(("field", "value"), [
        ("elo_rating", None),
        ("win_rate", True),
        ("mean_judge_confidence", "70"),
        ("min_battle_confidence", None),
        ("invocations", None),
        ("success_rate", True),
    ])
    def test_invalid_threshold_blocks_package(self, tmp_path, field, value):
        package = shutil.copytree(VALID_PKG, tmp_path / "pkg")
        manifest = load_manifest(package)
        manifest["criteria_snapshot"][field] = value
        (package / "manifest.json").write_text(json.dumps(manifest))

        [failure] = [r for r in run_validation(package) if not r.passed]
        assert failure.name == "criteria_thresholds"
        assert f"criteria_snapshot.{field} must be numeric" in failure.errors[0]

    def test_missing_threshold_is_reported_only_by_structure(self):
        manifest = load_manifest(VALID_PKG)
        del manifest["criteria_snapshot"]["elo_rating"]
        assert validate_manifest_structure(manifest).errors == ["criteria_snapshot.elo_rating missing"]
        assert validate_criteria_thresholds(manifest).passed

    def test_passing_criteria(self):
        manifest = load_manifest(VALID_PKG)
        result = validate_criteria_thresholds(manifest)
        assert result.passed

    def test_elo_boundary(self):
        manifest = load_manifest(VALID_PKG)
        # Exactly at threshold should pass
        manifest["criteria_snapshot"]["elo_rating"] = 1400
        result = validate_criteria_thresholds(manifest)
        elo_errors = [e for e in result.errors if "elo_rating" in e]
        assert len(elo_errors) == 0

        # One below should fail
        manifest["criteria_snapshot"]["elo_rating"] = 1399
        result = validate_criteria_thresholds(manifest)
        assert not result.passed
        assert any("elo_rating" in e for e in result.errors)

    def test_win_rate_boundary(self):
        manifest = load_manifest(VALID_PKG)
        manifest["criteria_snapshot"]["win_rate"] = 0.60
        result = validate_criteria_thresholds(manifest)
        wr_errors = [e for e in result.errors if "win_rate" in e]
        assert len(wr_errors) == 0

        manifest["criteria_snapshot"]["win_rate"] = 0.59
        result = validate_criteria_thresholds(manifest)
        assert any("win_rate" in e for e in result.errors)

    def test_judge_confidence_boundary(self):
        manifest = load_manifest(VALID_PKG)
        manifest["criteria_snapshot"]["mean_judge_confidence"] = 65
        result = validate_criteria_thresholds(manifest)
        conf_errors = [e for e in result.errors if "mean_judge_confidence" in e]
        assert len(conf_errors) == 0

        manifest["criteria_snapshot"]["mean_judge_confidence"] = 64
        result = validate_criteria_thresholds(manifest)
        assert any("mean_judge_confidence" in e for e in result.errors)

    def test_min_battle_confidence_boundary(self):
        manifest = load_manifest(VALID_PKG)
        manifest["criteria_snapshot"]["min_battle_confidence"] = 40
        result = validate_criteria_thresholds(manifest)
        assert all("min_battle_confidence" not in e for e in result.errors)

        manifest["criteria_snapshot"]["min_battle_confidence"] = 39
        result = validate_criteria_thresholds(manifest)
        assert any("min_battle_confidence" in e for e in result.errors)

    def test_telemetry_boundaries(self):
        manifest = load_manifest(VALID_PKG)
        for field, minimum in TELEMETRY_THRESHOLDS.items():
            manifest["criteria_snapshot"][field] = minimum
        result = validate_criteria_thresholds(manifest)
        assert result.passed

    def test_non_numeric_value(self):
        manifest = load_manifest(VALID_PKG)
        manifest["criteria_snapshot"]["elo_rating"] = "high"
        result = validate_criteria_thresholds(manifest)
        assert not result.passed
        assert any("numeric" in e for e in result.errors)


# --- Name collision ---


class TestNameCollision:
    def test_no_collision_new_skill(self):
        manifest = load_manifest(VALID_PKG)
        # example-review doesn't exist in skills/
        result = validate_name_collision(manifest)
        assert result.passed

    def test_collision_detected(self):
        manifest = load_manifest(VALID_PKG)
        # Use a slug that exists in skills/
        manifest["skill"]["slug"] = "audit"
        manifest["claudna"]["is_update"] = False
        result = validate_name_collision(manifest)
        assert not result.passed

    def test_collision_allowed_for_updates(self):
        manifest = load_manifest(VALID_PKG)
        manifest["skill"]["slug"] = "audit"
        manifest["claudna"]["is_update"] = True
        result = validate_name_collision(manifest)
        assert result.passed  # passes with a warning
        assert len(result.warnings) > 0


# --- Battle history ---


class TestBattleHistory:
    def test_valid_history(self):
        result = validate_battle_history(VALID_PKG / "battle-history.json")
        assert result.passed

    def test_missing_file_is_warning(self):
        result = validate_battle_history(Path("/nonexistent/battle-history.json"))
        assert result.passed  # optional file
        assert len(result.warnings) > 0

    def test_bad_json(self):
        pkg = make_temp_package(VALID_PKG)
        try:
            (pkg / "battle-history.json").write_text("not json")
            result = validate_battle_history(pkg / "battle-history.json")
            assert not result.passed
        finally:
            shutil.rmtree(pkg.parent)

    def test_low_final_elo(self):
        result = validate_battle_history(FAILING_PKG / "battle-history.json")
        assert not result.passed
        assert any("final ELO" in e for e in result.errors)

    def test_missing_record_fields(self):
        pkg = make_temp_package(VALID_PKG)
        try:
            data = json.loads((pkg / "battle-history.json").read_text())
            del data["record"]
            (pkg / "battle-history.json").write_text(json.dumps(data))
            result = validate_battle_history(pkg / "battle-history.json")
            assert not result.passed
        finally:
            shutil.rmtree(pkg.parent)

    def test_losing_streak_fails(self):
        result = validate_battle_history(FIXTURES / "losing-streak-history.json")
        assert not result.passed
        assert any("losing streak" in e for e in result.errors)

    def test_no_losing_streak_in_valid(self):
        # Valid package ends with a win — should not trigger streak check
        result = validate_battle_history(VALID_PKG / "battle-history.json")
        assert result.passed
        assert not any("losing streak" in e for e in result.errors)


# --- Telemetry summary ---


class TestTelemetrySummary:
    def test_valid_telemetry(self):
        result = validate_telemetry_summary(VALID_PKG / "telemetry-summary.json")
        assert result.passed

    def test_missing_file_is_warning(self):
        result = validate_telemetry_summary(Path("/nonexistent/telemetry-summary.json"))
        assert result.passed
        assert len(result.warnings) > 0

    def test_below_thresholds(self):
        result = validate_telemetry_summary(FAILING_PKG / "telemetry-summary.json")
        assert not result.passed
        assert len(result.errors) >= 3  # invocations, success_rate, distinct_users

    def test_missing_period(self):
        pkg = make_temp_package(VALID_PKG)
        try:
            data = json.loads((pkg / "telemetry-summary.json").read_text())
            del data["period"]
            (pkg / "telemetry-summary.json").write_text(json.dumps(data))
            result = validate_telemetry_summary(pkg / "telemetry-summary.json")
            assert not result.passed
        finally:
            shutil.rmtree(pkg.parent)


@pytest.mark.parametrize(("filename", "check_name"), [
    ("manifest.json", "manifest_parse"),
    ("battle-history.json", "battle_history"),
    ("telemetry-summary.json", "telemetry_summary"),
])
@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "1e999", "-1e999"])
def test_cli_rejects_nonfinite_package_evidence(filename, check_name, value):
    package = make_temp_package(VALID_PKG)
    try:
        replace_evidence_number(package, filename, value)
        proc = subprocess.run([sys.executable, str(VALIDATOR), str(package)],
                              capture_output=True, text=True, timeout=15)
        output = proc.stdout + proc.stderr
        assert proc.returncode == 1
        assert f"[FAIL] {check_name}" in output
        assert "not valid JSON" in output
        assert "Traceback" not in output
    finally:
        shutil.rmtree(package.parent)


@pytest.mark.parametrize(("filename", "finite_value"), [
    ("manifest.json", "0.92"),
    ("battle-history.json", "1487"),
    ("telemetry-summary.json", "0.92"),
])
def test_cli_accepts_finite_package_evidence(filename, finite_value):
    package = make_temp_package(VALID_PKG)
    try:
        replace_evidence_number(package, filename, finite_value)
        proc = subprocess.run([sys.executable, str(VALIDATOR), str(package)],
                              capture_output=True, text=True, timeout=15)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert proc.stdout.startswith(f"PASS: {package.name} -- all ")
        assert "Traceback" not in proc.stdout + proc.stderr
    finally:
        shutil.rmtree(package.parent)


# --- SKILL.md content validation ---


class TestSkillContent:
    def test_valid_skill(self):
        result = validate_skill_content(VALID_PKG / "SKILL.md")
        assert result.passed

    def test_stub_skill_fails(self):
        result = validate_skill_content(FAILING_PKG / "SKILL.md")
        assert not result.passed

    def test_missing_skill_md(self):
        result = validate_skill_content(Path("/nonexistent/SKILL.md"))
        assert not result.passed


# --- Integration: full pipeline ---


class TestFullPipeline:
    def test_valid_package_end_to_end(self):
        results = run_validation(VALID_PKG)
        assert all(r.passed for r in results)
        assert len(results) >= 7  # all check categories

    def test_failing_package_end_to_end(self):
        results = run_validation(FAILING_PKG)
        failed = [r.name for r in results if not r.passed]
        # Should fail on hash, skill contract, criteria, battle history, telemetry
        assert "content_hash" in failed
        assert "skill_contract" in failed
        assert "criteria_thresholds" in failed

    def test_missing_manifest_aborts_early(self):
        pkg = make_temp_package(VALID_PKG)
        try:
            (pkg / "manifest.json").unlink()
            results = run_validation(pkg)
            assert not all(r.passed for r in results)
            # Should have only the required_files check
            assert len(results) == 1
        finally:
            shutil.rmtree(pkg.parent)

    def test_mutated_skill_md_fails_hash(self):
        pkg = make_temp_package(VALID_PKG)
        try:
            skill_md = pkg / "SKILL.md"
            skill_md.write_text(skill_md.read_text() + "\nExtra content appended.")
            results = run_validation(pkg)
            hash_check = next(r for r in results if r.name == "content_hash")
            assert not hash_check.passed
        finally:
            shutil.rmtree(pkg.parent)


# --- untrusted package must not escape skills/ or hide a symlink ---


validate_skill_identity = _mod.validate_skill_identity
validate_package_safety = _mod.validate_package_safety


def _write_manifest(pkg: Path, mutate) -> None:
    m = json.loads((pkg / "manifest.json").read_text())
    mutate(m)
    (pkg / "manifest.json").write_text(json.dumps(m))


class TestSkillIdentity:
    def test_valid_fixture_identity_passes(self):
        m = load_manifest(VALID_PKG)
        assert validate_skill_identity(m, VALID_PKG / "SKILL.md").passed

    def test_slug_with_parent_traversal_fails(self):
        pkg = make_temp_package(VALID_PKG)
        _write_manifest(pkg, lambda m: m["skill"].__setitem__("slug", "../evil"))
        assert not validate_skill_identity(load_manifest(pkg), pkg / "SKILL.md").passed

    def test_slug_absolute_path_fails(self):
        pkg = make_temp_package(VALID_PKG)
        _write_manifest(pkg, lambda m: m["skill"].__setitem__("slug", "/etc/cron.d/x"))
        assert not validate_skill_identity(load_manifest(pkg), pkg / "SKILL.md").passed

    def test_slug_with_slash_fails(self):
        pkg = make_temp_package(VALID_PKG)
        _write_manifest(pkg, lambda m: m["skill"].__setitem__("slug", "a/b"))
        assert not validate_skill_identity(load_manifest(pkg), pkg / "SKILL.md").passed

    def test_slug_not_matching_frontmatter_name_fails(self):
        pkg = make_temp_package(VALID_PKG)
        # a valid kebab slug that is NOT the skill's real name
        _write_manifest(pkg, lambda m: m["skill"].__setitem__("slug", "totally-different"))
        assert not validate_skill_identity(load_manifest(pkg), pkg / "SKILL.md").passed

    def test_empty_slug_fails(self):
        pkg = make_temp_package(VALID_PKG)
        _write_manifest(pkg, lambda m: m["skill"].__setitem__("slug", ""))
        assert not validate_skill_identity(load_manifest(pkg), pkg / "SKILL.md").passed


class TestPackageSafety:
    def test_valid_package_has_no_symlinks(self):
        assert validate_package_safety(VALID_PKG).passed

    def test_symlink_in_package_fails(self):
        pkg = make_temp_package(VALID_PKG)
        (pkg / "evil-link").symlink_to("/etc/passwd")
        assert not validate_package_safety(pkg).passed

    def test_symlinked_support_dir_fails(self):
        pkg = make_temp_package(VALID_PKG)
        (pkg / "sub").mkdir()
        (pkg / "sub" / "link").symlink_to("../../")
        assert not validate_package_safety(pkg).passed


class TestNonFiniteThresholdsRejected:
    def test_nan_elo_does_not_pass_silently(self):
        pkg = make_temp_package(VALID_PKG)
        # NaN < threshold is False, so a naive `< minimum` gate would PASS it.
        raw = (pkg / "manifest.json").read_text()
        m = json.loads(raw)
        m["criteria_snapshot"]["elo_rating"] = 99999
        (pkg / "manifest.json").write_text(
            json.dumps(m).replace("99999", "NaN")
        )
        results = run_validation(pkg)
        assert any(not r.passed for r in results), "NaN elo_rating passed validation"
