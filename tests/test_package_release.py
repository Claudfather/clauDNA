"""Exact-ref exports and packaged fixture evidence; no installed host state."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from package_release import PackageError, build, digest, package_version, safe_path  # noqa: E402
from qualify_package import (filesystem_snapshot, fixture_environment, qualify,  # noqa: E402
                             read_tree, snapshot_digest, verify_package)


@pytest.fixture(autouse=True)
def isolated_maintainer_owner(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDNA_STATE_DIR", str(tmp_path / "owned state"))


def git(root, *args):
    env = {"PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_AUTHOR_NAME": "Package fixture", "GIT_AUTHOR_EMAIL": "fixture@localhost",
           "GIT_COMMITTER_NAME": "Package fixture", "GIT_COMMITTER_EMAIL": "fixture@localhost"}
    return subprocess.check_output(["git", "-C", str(root), *args], env=env, text=True).strip()


@pytest.fixture
def repo(tmp_path):
    """The isolated source-check export includes the complete candidate tooling."""
    path = tmp_path / "repo"
    git(ROOT, "clone", "--quiet", "--no-hardlinks", str(ROOT), str(path))
    return path


def commit(repo):
    git(repo, "add", "--all")
    git(repo, "commit", "--quiet", "-m", "package fixture")
    return git(repo, "rev-parse", "HEAD")


def _version_files(versions):
    return {
        f".{host}-plugin/plugin.json": ("100644", json.dumps({"version": version}).encode())
        for host, version in zip(("claude", "cursor", "codex"), versions)
    }


@pytest.mark.parametrize("version", [
    "1.2.3\n", "١.٢.٣", "1.2.3-rc1", "", None, False, 0, [], {},
])
def test_package_version_rejects_non_numeric_or_non_ascii_versions(version):
    with pytest.raises(PackageError, match="invalid package version"):
        package_version(_version_files([version] * 3))


def test_package_version_accepts_leading_zero_and_keeps_agreement_check():
    assert package_version(_version_files(["01.2.3"] * 3)) == "01.2.3"
    with pytest.raises(PackageError, match="manifest versions disagree"):
        package_version(_version_files(["1.2.3", "1.2.4", "1.2.3"]))


def test_package_tree_cannot_skip_a_directory_with_a_read_error(tmp_path, monkeypatch):
    branch = tmp_path / "subtree"
    branch.mkdir()
    (branch / "tracked").write_text("required contents")
    branch.chmod(0o555)
    tmp_path.chmod(0o555)
    scandir = os.scandir

    def deny_subtree(path):
        if Path(path) == branch:
            raise PermissionError("cannot read staged subtree")
        return scandir(path)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(os, "scandir", deny_subtree)
            with pytest.raises(PermissionError, match="cannot read staged subtree"):
                read_tree(tmp_path)
        branch.chmod(0o000)
        with pytest.raises(PackageError, match="staged directory is not read-only"):
            read_tree(tmp_path)
    finally:
        branch.chmod(0o700)
        tmp_path.chmod(0o700)


def test_reproducible_full_tracked_export_ignores_dirty_files_and_export_attributes(repo, tmp_path):
    (repo / "fixture-run.sh").write_text("#!/bin/sh\nexit 0\n")
    (repo / "fixture-run.sh").chmod(0o755)
    (repo / "fixture-data.txt").write_text("$Format:%H$\n")
    (repo / ".gitattributes").write_text("fixture-run.sh export-ignore\nfixture-data.txt export-subst\n")
    ref = commit(repo)
    (repo / "README.md").write_text("dirty secret excluded")
    (repo / "untracked-secret").write_text("excluded")
    first, second = tmp_path / "first output", tmp_path / "second"
    receipt = build(repo, ref, first, standalone=True)
    build(repo, ref, second, standalone=True)
    for name in ("package.tar.gz", "receipt.json", "package.sha256", "claude-marketplace.json"):
        assert (first / name).read_bytes() == (second / name).read_bytes()
    assert receipt == verify_package(first)
    assert receipt["commit"] == ref
    assert "dirty secret" not in (first / "package/README.md").read_text()
    assert not (first / "package/untracked-secret").exists()
    assert (first / "package/fixture-data.txt").read_text() == "$Format:%H$\n"
    assert (first / "package/fixture-run.sh").stat().st_mode & 0o777 == 0o555
    assert (first / "package/fixture-data.txt").stat().st_mode & 0o777 == 0o444
    with tarfile.open(first / "package.tar.gz") as archive:
        members = archive.getmembers()
        assert [entry.name for entry in members] == sorted(receipt["files"])
        assert archive.getmember("fixture-run.sh").mode == 0o755
        assert archive.getmember("fixture-data.txt").mode == 0o644
        assert all(entry.uid == entry.gid == entry.mtime == 0 and not entry.uname and not entry.gname
                   and entry.isfile() for entry in members)
    header = (first / "package.tar.gz").read_bytes()[:10]
    assert header[3] == 0 and header[4:8] == b"\0" * 4  # no filename or timestamp
    descriptor = json.loads((first / "claude-marketplace.json").read_text())
    assert descriptor["plugins"][0]["source"] == {
        "source": "github", "repo": "Claudfather/clauDNA", "sha": ref}
    assert "sha" not in json.loads((first / "package/.claude-plugin/marketplace.json").read_text())["plugins"][0]["source"]


def test_explicit_ref_resolved_once_even_when_branch_moves(repo, tmp_path, monkeypatch):
    import package_release

    before = git(repo, "rev-parse", "HEAD")
    original = package_release.tracked_files

    def move_branch(root, resolved):
        (repo / "late-file").write_text("must not ship")
        commit(repo)
        return original(root, resolved)

    monkeypatch.setattr(package_release, "tracked_files", move_branch)
    result = build(repo, "HEAD", tmp_path / "output", standalone=True)
    assert result["commit"] == before and "late-file" not in result["files"]


@pytest.mark.parametrize("relative", ["", ".", "../file", "/file", "a/../b", "a//b", "./file",
                                      "a\\b", ".git/config", "x/.GiT/config", "line\nbreak"])
def test_path_escape_or_nonportable_name_is_rejected(relative):
    with pytest.raises(PackageError, match="unsafe tracked path"):
        safe_path(relative)


@pytest.mark.parametrize("mode", ["symlink", "submodule"])
def test_git_links_and_submodules_are_rejected(repo, tmp_path, mode):
    if mode == "symlink":
        (repo / "escaping-link").symlink_to("../../outside")
    else:
        git(repo, "update-index", "--add", "--cacheinfo", "160000", git(repo, "rev-parse", "HEAD"), "gitlink")
    if mode == "symlink":
        ref = commit(repo)
    else:
        git(repo, "commit", "--quiet", "-m", "package gitlink fixture")
        ref = git(repo, "rev-parse", "HEAD")
    with pytest.raises(PackageError, match="unsupported tracked mode"):
        build(repo, ref, tmp_path / "output", standalone=True)
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize("kind", ["directory", "symlink"])
def test_existing_output_is_never_clobbered(repo, tmp_path, kind):
    output = tmp_path / "existing"
    if kind == "directory":
        output.mkdir()
        (output / "keep").write_text("retained")
    else:
        output.symlink_to(tmp_path / "missing")
    with pytest.raises(FileExistsError):
        build(repo, "HEAD", output, standalone=True)
    assert output.is_symlink() if kind == "symlink" else (output / "keep").read_text() == "retained"


def test_qualification_toolchain_failure_precedes_output_writes(repo, tmp_path, monkeypatch):
    import release_toolchain

    def unavailable():
        raise release_toolchain.ToolchainError("isolated development toolchain unavailable")

    monkeypatch.setattr(release_toolchain, "ensure_toolchain", unavailable)
    rejected = tmp_path / "rejected"
    with pytest.raises(release_toolchain.ToolchainError, match="toolchain unavailable"):
        build(repo, "HEAD", rejected, qualify=True, standalone=True)
    assert not rejected.exists()

    # Pure packaging still needs only stdlib; standalone qualification also
    # fails without allocating fixture state or recording passing evidence.
    output = tmp_path / "stdlib-package"
    receipt = build(repo, "HEAD", output, standalone=True)
    with pytest.raises(release_toolchain.ToolchainError, match="toolchain unavailable"):
        qualify(output, standalone=True)
    assert verify_package(output) == receipt
    assert not (output / "qualification.json").exists() and not list(output.glob("fixture-*"))


def test_fixture_environment_does_not_inherit_secrets_or_provider_config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-leak")
    monkeypatch.setenv("CLAUDNA_ROOT", "hostile")
    monkeypatch.setenv("PYTHONPATH", "hostile")
    env = fixture_environment(tmp_path)
    assert "must-not-leak" not in env.values()
    assert not {"ANTHROPIC_API_KEY", "CLAUDNA_ROOT", "PYTHONPATH"} & env.keys()
    assert all(env[name] == "0" for name in ("CLAUDNA_SESSION_BRIEFING", "CLAUDNA_SESSION_SUMMARY",
                                            "CLAUDNA_HARVEST", "CLAUDNA_CAPTURE_PROMPTS", "CLAUDNA_TELEMETRY"))
    result = subprocess.run([str(tmp_path / "bin/claude")], env=env, capture_output=True)
    assert result.returncode == 97 and (tmp_path / "home/provider-attempt").read_text() == "rejected"


def test_staged_lifecycle_and_doctor_are_deterministic_fixture_only_evidence(repo, tmp_path, maintainer_toolchain):
    first, second = tmp_path / "first", tmp_path / "second"
    receipt = build(repo, "HEAD", first, qualify=True, standalone=True)
    build(repo, "HEAD", second, qualify=True, standalone=True)
    result = json.loads((first / "qualification.json").read_text())
    assert (first / "qualification.json").read_bytes() == (second / "qualification.json").read_bytes()
    assert result["commit"] == receipt["commit"] and result["archive_sha256"] == receipt["archive"]["sha256"]
    assert "observed exited" in result["filesystem"]["detached_worker"]
    assert result["filesystem"]["writable_package"] == "unchanged"
    assert result["filesystem"]["native_recovery_acceptance"] == "unknown"
    assert result["storage_cutover"].startswith("blocked:")
    assert result["status"] == "pass" and result["native_acceptance"] == "unknown"
    assert result["full_source_check"] == "not_run"
    assert set(result["fixtures"]) == {"claude-code", "codex"}
    assert result["fixtures"]["codex"]["agent_cli"] == "codex"
    assert result["fixtures"]["claude-code"]["agent_cli"] == "claude"
    assert not list(first.glob("fixture-*"))
    assert verify_package(first) == receipt
    with pytest.raises(PackageError, match="already exists"):
        qualify(first, standalone=True)

    # Inspect an already-qualified output without toolchain/owner setup, even
    # when provider sandboxes and development imports are unavailable.
    env_dir = tmp_path / "inspection"
    env_dir.mkdir()
    env = fixture_environment(env_dir)
    before = filesystem_snapshot(env_dir), filesystem_snapshot(first)
    result, report = inspect_package(first, env=env)
    assert result.returncode == 0 and result.stderr == ""
    assert report["package"]["status"] == "verified"
    assert report["fixture_qualification"] == report["source_check"] == "not_inspected"
    assert all(rows == [{"status": "unknown", "reason": "no observation selected"}]
               for rows in report["observations"].values())
    assert before == (filesystem_snapshot(env_dir), filesystem_snapshot(first))


def inspect_package(output, selections=(), *, anchor=None, env=None):
    if anchor is None:
        anchor = digest((output / "receipt.json").read_bytes())
    argv = [sys.executable, "-S", "-B", str(ROOT / "scripts/qualify_package.py"),
            "--inspect-workflow", "--package", str(output), "--expected-receipt-sha256", anchor]
    for kind, path, expected in selections:
        argv.extend(("--observation", kind, str(path), expected))
    result = subprocess.run(argv, env=env, capture_output=True, text=True, check=False, timeout=30)
    return result, json.loads(result.stdout)


def workflow_observation(receipt, kind):
    candidate = {"commit": receipt["commit"], "version": receipt["version"],
                 "archive_sha256": receipt["archive"]["sha256"],
                 "files_sha256": snapshot_digest(receipt["files"])}
    observation = {"schema": "claudna.package-workflow-observation/1", "kind": kind, "candidate": candidate,
                   "host": "codex-cli", "host_version": "0.0.0-fixture", "scenario": "resume",
                   "loaded_package": {"loaded_from": "/synthetic/loaded", "files_sha256": candidate["files_sha256"]},
                   "status": "pass", "outcome": "synthetic captured outcome"}
    if kind == "consumer":
        observation.update(consumer="synthetic-reader", consumer_version="1.2.3", contract="handoff/2")
    return observation


def observation_file(tmp_path, name, observation):
    path = tmp_path / f"{name}.json"
    raw = json.dumps(observation).encode()
    path.write_bytes(raw)
    return observation["kind"], path, digest(raw)


def test_inspection_separately_reports_selected_observations_and_known_failure(repo, tmp_path):
    output = tmp_path / "output"
    receipt = build(repo, "HEAD", output, standalone=True)
    native = workflow_observation(receipt, "native")
    consumer = workflow_observation(receipt, "consumer")
    recovery = workflow_observation(receipt, "recovery")
    recovery.update(status="fail", outcome="loaded candidate could not resolve retained handoff")
    selections = [observation_file(tmp_path, "native", native), observation_file(tmp_path, "consumer", consumer),
                  observation_file(tmp_path, "recovery", recovery)]
    before = filesystem_snapshot(tmp_path)
    result, report = inspect_package(output, selections)
    assert result.returncode == 0 and report["evidence_class"] == "supplied observations"
    for value in (native, consumer, recovery):
        row, = report["observations"][value["kind"]]
        assert row["status"] == value["status"] and row["supplied_observation"] == value
    assert before == filesystem_snapshot(tmp_path)


def test_inspection_keeps_missing_malformed_stale_mixed_and_conflicting_observations_unknown(repo, tmp_path):
    output = tmp_path / "output"
    receipt = build(repo, "HEAD", output, standalone=True)
    native = workflow_observation(receipt, "native")
    genuine = observation_file(tmp_path, "genuine", native)
    conflict = observation_file(tmp_path, "conflict", {**native, "status": "fail"})
    mixed = observation_file(tmp_path, "mixed", {**native, "candidate":
                             {**native["candidate"], "commit": "0" * 40}})
    missing_proof = observation_file(tmp_path, "missing-proof", {**native, "loaded_package": {}})
    malformed = tmp_path / "malformed.json"
    malformed.write_bytes(b'{"kind":"native","kind":"consumer"}')
    large = observation_file(tmp_path, "oversize", {**native, "outcome": "x" * (1024 * 1024)})
    changed = observation_file(tmp_path, "changed", native | {"scenario": "new"})
    changed[1].write_bytes(b"modified since retention")
    result, report = inspect_package(output, [genuine, conflict, mixed, missing_proof,
                                     ("native", malformed, digest(malformed.read_bytes())),
                                     large, changed, ("native", tmp_path / "missing", "1" * 64)])
    assert result.returncode == 0
    rows = report["observations"]["native"]
    assert all(row["status"] == "unknown" and "supplied_observation" not in row for row in rows)
    assert [row["reason"] for row in rows] == [
        "duplicate or conflicting observations for the same subject",
        "duplicate or conflicting observations for the same subject",
        "observation refers to a different candidate", "actual loaded package proof missing or different",
        "duplicate JSON field", "observation exceeds 1 MiB", "observation digest mismatch",
        "observation missing or unreadable",
    ]
    _, duplicate = inspect_package(output, [genuine, genuine])
    assert all(row["status"] == "unknown" and "more than once" in row["reason"]
               for row in duplicate["observations"]["native"])
    unattested = observation_file(tmp_path, "unknown", {**native, "status": "unknown"})
    _, observed_unknown = inspect_package(output, [unattested])
    assert observed_unknown["observations"]["native"][0]["status"] == "unknown"


def test_inspection_rejects_coherent_false_commit_and_missing_base_receipt(repo, tmp_path):
    output = tmp_path / "output"
    receipt = build(repo, "HEAD", output, standalone=True)
    receipt_path = output / "receipt.json"
    original_receipt = receipt_path.read_bytes()
    retained = digest(original_receipt)
    selected = observation_file(tmp_path, "native", workflow_observation(receipt, "native"))
    false_commit = "0" * 40
    descriptor_path = output / "claude-marketplace.json"
    original_descriptor = descriptor_path.read_bytes()
    descriptor = json.loads(original_descriptor)
    descriptor["plugins"][0]["source"]["sha"] = false_commit
    descriptor_path.write_text(json.dumps(descriptor))
    receipt.update(commit=false_commit, descriptor={"name": descriptor_path.name,
                                                   "sha256": digest(descriptor_path.read_bytes())})
    receipt_path.write_text(json.dumps(receipt))
    assert verify_package(output)["commit"] == false_commit  # Internal agreement alone accepts the forgery.
    result, report = inspect_package(output, [selected], anchor=retained)
    assert result.returncode == 1 and report["package"]["reason"] == "release receipt digest mismatch"
    assert report["observations"]["native"][0]["status"] == "unknown"

    receipt_path.unlink()
    result, report = inspect_package(output, anchor=retained)
    assert result.returncode == 1 and report["package"]["status"] == "failed"

    receipt_path.write_bytes(original_receipt)
    descriptor_path.write_bytes(original_descriptor)
    (output / "package.tar.gz").write_bytes(b"archive from another candidate")
    result, report = inspect_package(output, anchor=retained)
    assert result.returncode == 1 and report["package"]["reason"] == "archive differs from staged tracked files"


@pytest.mark.parametrize("relative", ["plugin-hooks/lib/state-dir.sh", "lib/claudna/session_store/schema.py",
                                      "skills/audit/SKILL.md"])
def test_missing_tracked_runtime_or_catalog_closure_fails(repo, tmp_path, relative, maintainer_toolchain):
    (repo / relative).unlink()
    ref = commit(repo)
    with pytest.raises((PackageError, OSError)):
        build(repo, ref, tmp_path / "output", qualify=True, standalone=True)
    assert not (tmp_path / "output/qualification.json").exists()


def commit_resource_change(repo):
    """Refresh the source inventory so the tests reach the behavior under test."""
    subprocess.run([sys.executable, "-B", "scripts/generate_package_support.py"], cwd=repo, check=True)
    return commit(repo)


@pytest.mark.parametrize("relative", ["skills/claudron/lookup.md", "skills/_shared/audit-lens-contract.md"])
def test_missing_ancillary_skill_resource_fails_even_with_ambient_ci_scoping(
    repo, tmp_path, monkeypatch, relative, maintainer_toolchain,
):
    # Refresh hashes to isolate the staged validators. They must still catch
    # the surviving SKILL.md reference with a current catalog, even when
    # the caller is a CI process that could otherwise demote untouched errors.
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("PR_LABELS", "")
    (repo / relative).unlink()
    ref = commit_resource_change(repo)
    output = tmp_path / "output"
    receipt = build(repo, ref, output, standalone=True)
    assert relative not in receipt["files"]
    assert verify_package(output) == receipt
    with pytest.raises(PackageError, match="packaged command failed"):
        qualify(output, standalone=True)
    assert not (output / "qualification.json").exists()


@pytest.mark.parametrize("body", ["#!/bin/bash\nexit 0\n",
                                  '#!/bin/bash\nmkdir -p "$CLAUDNA_STATE_DIR/hooks"\n'
                                  'echo failed > "$CLAUDNA_STATE_DIR/hooks/errors.log"\nexit 0\n'])
def test_fail_open_hook_is_not_passing_evidence(repo, tmp_path, body, maintainer_toolchain):
    (repo / "plugin-hooks/session-store.sh").write_text(body)
    ref = commit_resource_change(repo)
    with pytest.raises((PackageError, OSError)):
        build(repo, ref, tmp_path / "output", qualify=True, standalone=True)
    assert not (tmp_path / "output/qualification.json").exists()


def test_ignored_optout_is_detected(repo, tmp_path, maintainer_toolchain):
    hook = repo / "plugin-hooks/session-store.sh"
    hook.write_text(hook.read_text().replace('[ "${CLAUDNA_SESSION_STORE:-1}" = "0" ] && exit 0', ""))
    ref = commit_resource_change(repo)
    with pytest.raises(PackageError, match="opt-out"):
        build(repo, ref, tmp_path / "output", qualify=True, standalone=True)


def test_unexpected_provider_attempt_is_rejected_locally(repo, tmp_path, maintainer_toolchain):
    hook = repo / "plugin-hooks/session-store.sh"
    hook.write_text(hook.read_text().replace("#!/bin/bash", "#!/bin/bash\nclaude >/dev/null 2>&1 || true", 1))
    ref = commit_resource_change(repo)
    with pytest.raises(PackageError, match="provider command"):
        build(repo, ref, tmp_path / "output", qualify=True, standalone=True)
    assert not (tmp_path / "output/qualification.json").exists()


@pytest.mark.parametrize("change", ["checksum", "receipt", "tree_mode", "descriptor"])
def test_tampering_fails_binding_before_execution(repo, tmp_path, change):
    output = tmp_path / "output"
    build(repo, "HEAD", output, standalone=True)
    if change == "tree_mode":
        (output / "package/README.md").chmod(0o644)
    elif change == "checksum":
        (output / "package.sha256").write_text("wrong")
    elif change == "descriptor":
        path = output / "claude-marketplace.json"
        document = json.loads(path.read_text())
        document["plugins"][0]["source"]["sha"] = "0" * 40
        path.write_text(json.dumps(document))
    else:
        path = output / "receipt.json"
        document = json.loads(path.read_text())
        document["archive"]["sha256"] = "0" * 64
        path.write_text(json.dumps(document))
    with pytest.raises(PackageError):
        qualify(output, standalone=True)
    assert not (output / "qualification.json").exists()


def test_package_requires_owner_and_retains_native_export_receipt(repo, tmp_path, monkeypatch):
    output = tmp_path / "explicit export"
    with pytest.raises(ValueError, match="native identity required"):
        build(repo, "HEAD", output)
    assert not output.exists() and not (tmp_path / "owned state").exists()
    monkeypatch.setenv("CODEX_THREAD_ID", "package-native-fixture")
    receipt = build(repo, "HEAD", output)
    owner = tmp_path / "owned state/sessions/package-native-fixture"
    records = list((owner / "artifacts").glob("package-*.json"))
    assert len(records) == 1 and records[0].stat().st_mode & 0o777 == 0o600
    canonical = json.loads(records[0].read_text())
    assert canonical["owner_kind"] == "session" and canonical["owner_id"] == "package-native-fixture"
    assert canonical["commit"] == receipt["commit"]
    assert canonical["archive_sha256"] == receipt["archive"]["sha256"]
    assert canonical["export"] == str(output)
    assert not (owner / "lifecycle.jsonl").exists()
    assert not (tmp_path / "owned state/operations").exists()


def test_qualification_detects_actual_host_sentinel_mutation(repo, tmp_path, maintainer_toolchain):
    hook = repo / "plugin-hooks/session-store.sh"
    hook.write_text(hook.read_text().replace("#!/bin/bash", "#!/bin/bash\nprintf changed > \"$HOME/.claude/settings.json\"", 1))
    ref = commit_resource_change(repo)
    with pytest.raises(PackageError, match="protected host/project"):
        build(repo, ref, tmp_path / "output", qualify=True, standalone=True)
    assert not (tmp_path / "output/qualification.json").exists()
    assert list((tmp_path / "owned state/operations").glob("*/artifacts/package-*.json"))
    assert list((tmp_path / "owned state/operations").glob("*/scratch/fixture-*"))
    assert not list((tmp_path / "owned state/operations").glob("*/artifacts/qualification-*.json"))


def test_qualification_detects_writable_only_package_mutation(repo, tmp_path, maintainer_toolchain):
    hook = repo / "plugin-hooks/session-store.sh"
    injection = '#!/bin/bash\nif [ -w "$(dirname "$0")" ]; then touch "$(dirname "$0")/unexpected-cache"; fi'
    hook.write_text(hook.read_text().replace("#!/bin/bash", injection, 1))
    ref = commit_resource_change(repo)
    with pytest.raises(PackageError, match="writable package changed"):
        build(repo, ref, tmp_path / "output", qualify=True, standalone=True)
    assert not (tmp_path / "output/qualification.json").exists()


def test_snapshot_records_content_modes_creation_and_deletion(tmp_path):
    from qualify_package import filesystem_snapshot

    directory = tmp_path / "observed"
    assert filesystem_snapshot(directory) == {}
    directory.mkdir(mode=0o700)
    target = directory / "sentinel"
    target.write_text("before")
    target.chmod(0o600)
    before = filesystem_snapshot(directory)
    target.write_text("after")
    target.chmod(0o400)
    changed = filesystem_snapshot(directory)
    assert changed["sentinel"]["sha256"] != before["sentinel"]["sha256"]
    assert changed["sentinel"]["mode"] == 0o400
    target.unlink()
    assert "sentinel" not in filesystem_snapshot(directory)
    target.symlink_to(directory / "absent")
    assert filesystem_snapshot(directory)["sentinel"]["type"] == "link"
    assert filesystem_snapshot(target)["."]["type"] == "link"


@pytest.mark.parametrize("relative", ["hooks/errors.log", "sessions/fixture/hooks/session-store.stderr",
                                     "sessions/fixture/hooks/errors.log.old"])
def test_qualification_checks_relocated_and_rotated_error_payloads(tmp_path, relative):
    from qualify_package import no_hook_errors

    target = tmp_path / relative
    target.parent.mkdir(parents=True)
    target.write_text("")
    no_hook_errors(tmp_path)
    target.write_text("synthetic fail-open error")
    with pytest.raises(PackageError, match="recorded errors"):
        no_hook_errors(tmp_path)


def test_denied_fixture_cleanup_retains_exact_work_and_no_passing_receipt(
        repo, tmp_path, maintainer_toolchain, monkeypatch):
    import qualify_package

    original = qualify_package.shutil.rmtree
    denied = []

    def remove(path, *args, **kwargs):
        if Path(path).name.startswith("fixture-"):
            denied.append(Path(path))
            raise PermissionError("fixture cleanup denied")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(qualify_package.shutil, "rmtree", remove)
    with pytest.raises(PermissionError, match="cleanup denied"):
        build(repo, "HEAD", tmp_path / "output", qualify=True, standalone=True)
    assert len(denied) == 1 and denied[0].is_dir()
    assert denied[0].is_relative_to(tmp_path / "owned state/operations")
    assert not (tmp_path / "output/qualification.json").exists()
    assert not list((tmp_path / "owned state/operations").glob("*/artifacts/qualification-*.json"))


def test_status_fixture_requires_independent_parent_and_exact_readback(repo, tmp_path):
    from discovery_fixture import _check_status_tree, status_fixture, verify_status_fixture
    from qualify_package import read_observation

    output = tmp_path / "parent"
    parent = build(repo, "HEAD", output, standalone=True)
    pin = digest((output / "receipt.json").read_bytes())
    surface = "grok-build-cli-personal"
    files, expected = status_fixture(output, pin, surface=surface)
    assert status_fixture(output, pin, surface=surface) == (files, expected)
    assert list(expected["files"]) == sorted(files)
    assert expected["parent"]["commit"] == parent["commit"]
    assert expected["parent"]["archive_sha256"] == parent["archive"]["sha256"]
    with pytest.raises(PackageError):
        status_fixture(output, "0" * 64, surface=surface)
    home = tmp_path / "home"
    base = home / ".grok/skills"
    for name, data in files.items():
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o444)
    directories = [base, base / "_shared", base / "claudna-status"]
    for path in directories:
        path.chmod(0o555)
    selected = snapshot_digest(expected)

    def check(expectation=selected):
        return verify_status_fixture(output, pin, home, expectation, surface=surface)

    try:
        assert check() == {"disk": "match", "native": "unknown"}
        with pytest.raises(PackageError, match="unexpected fixture selection"):
            check(snapshot_digest({**expected, "surface": "different"}))
        subset = {**expected, "files": dict(expected["files"])}
        subset["files"].pop("claudna-status/status.md")
        with pytest.raises(PackageError, match="unexpected fixture selection"):
            check(snapshot_digest(subset))
        target = base / "claudna-status/status.md"
        for mutation in ("missing", "changed", "extra", "mode", "symlink", "hardlink", "directory"):
            target.parent.chmod(0o755)
            extra = target.with_name("extra")
            target.unlink(missing_ok=True)
            if mutation == "symlink":
                target.symlink_to(output / "package/skills/claudron/status.md")
            elif mutation == "hardlink":
                os.link(output / "package/skills/claudron/status.md", target)
            elif mutation != "missing":
                target.write_bytes(b"other" if mutation == "changed" else files["claudna-status/status.md"])
                target.chmod(0o555 if mutation == "mode" else 0o444)
            if mutation == "extra":
                extra.write_bytes(b"")
                extra.chmod(0o444)
            if mutation == "directory":
                extra.mkdir(mode=0o555)
                extra.chmod(0o555)
            target.parent.chmod(0o555)
            with pytest.raises(PackageError):
                _check_status_tree(home, expected["root"], expected["files"])
            target.parent.chmod(0o755)
            if extra.is_dir():
                extra.rmdir()
            else:
                extra.unlink(missing_ok=True)
        # The same child cannot serve as full-package v1 observation evidence.
        native = workflow_observation(parent, "native")
        native["loaded_package"]["files_sha256"] = snapshot_digest(expected["files"])
        kind, path, sha = observation_file(tmp_path, "child", native)
        with pytest.raises(PackageError, match="actual loaded package"):
            read_observation(path, sha, native["candidate"], kind)
    finally:
        for path in directories:
            path.chmod(0o755)
