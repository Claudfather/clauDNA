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
                             read_tree, snapshot_digest, verify_package, verify_portable)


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


def test_portable_export_is_optional_reproducible_and_self_contained(repo, tmp_path, maintainer_toolchain):
    import yaml

    ref = git(repo, "rev-parse", "HEAD")
    original = tmp_path / "default"
    parent = build(repo, ref, original, standalone=True)
    assert not (original / "portable").exists()
    (repo / "skills/verify-completion/SKILL.md").write_text("uncommitted content")
    (repo / "agents/spec-reviewer.md").write_text("uncommitted role")
    (repo / "plugin.json").write_text("untracked content")
    # Match a maintainer exporting to ../dist from the checkout.
    first = repo / ".." / "with portable"
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    second = alias / "repeat"
    for output in (first, second):
        assert build(repo, ref, output, standalone=True, portable=True) == parent
        assert verify_package(output) == parent
    child = first / "portable"
    for name in ("package.tar.gz", "package.sha256", "receipt.json"):
        assert (child / name).read_bytes() == (second / "portable" / name).read_bytes()
    tree = read_tree(child / "package")
    references = "skills/claudna-verify-completion/references"
    visual = f"{references}/visual-evidence.md"
    reviewers = {"spec-reviewer", "code-reviewer"}
    planning = {"weigh-development-paths", "forge", "adversarial-review", "product-vision", "product-enhance"}
    discovery = {"gap-categories.md", "intent-interview-questions.md"}
    skills = {"status", "verify-completion", "synthesize", "audit", "investigate-app"} | planning
    assert set(tree) == ({"plugin.json", visual}
                         | {f"skills/claudna-{name}/SKILL.md" for name in skills}
                         | {f"skills/claudna-audit/references/{lens}.md"
                            for lens in ("tech-debt", "booby-traps", "docs", "access-path")}
                         | {f"{references}/{name}.md" for name in reviewers})
    assert all(mode == "100644" for mode, _ in tree.values())
    assert json.loads(tree["plugin.json"][1]) == {
        "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
        "name": "claudna-portable", "version": parent["version"],
    }
    for name in skills:
        raw = tree[f"skills/claudna-{name}/SKILL.md"][1].decode()
        header, body = raw.split("\n---\n", 1)
        fields = yaml.safe_load(header)
        assert set(fields) == {"name", "description"}
        assert fields["name"] == f"claudna-{name}" and 0 < len(fields["description"]) <= 1024
        assert len(body.encode()) <= 24000 and (len(raw.splitlines()) <= 800)
        if name in planning:
            assert "in chat" in fields["description"]
            assert "Stay read-only" in body and "Only `--output session`" in body
            assert "Never read session artifacts" in body and "Do not write" in body
            assert "stop" in body and "no independent review" in body
            for marker in ("--auto", "--dispatch", "--reforge", "--output github", "<scratch>", "<artifacts>",
                           "EnterPlanMode", "ExitPlanMode", "AskUserQuestion", "subagent", "`/", "## Autonomous Mode"):
                assert marker not in raw
    synthesis = tree["skills/claudna-synthesize/SKILL.md"][1]
    assert b"Run only when directly requested by the user" in synthesis
    assert b"Do not invoke implicitly" in synthesis
    assert b"commission or perform new research" in synthesis
    assert b"Do not write, publish or transfer" in synthesis
    source_body = (first / "package/skills/synthesize/SKILL.md").read_bytes().split(b"\n---\n", 1)[1]
    paragraphs = source_body.split(b"\n\n")
    native = [p for p in paragraphs if p.startswith(b"> **Codex:**")]
    assert len(native) == 1 and b"../_shared/codex-tools.md" in native[0]
    assert b"../_shared/codex-tools.md" not in synthesis
    source_without_mapping = b"\n\n".join(p for p in paragraphs if p != native[0])
    assert synthesis.split(b"\n---\n", 1)[1].strip().endswith(source_without_mapping.strip())
    assert all("claudna-ironclad" not in path for path in tree)
    status = tree["skills/claudna-status/SKILL.md"][1]
    assert b"command -v claudron" in status and b"Claudron unavailable (absent)" in status
    assert b"claudron status" not in status and b"claudron init" not in status
    verification = tree["skills/claudna-verify-completion/SKILL.md"][1]
    assert b"references/visual-evidence.md" in verification and b"<HARD-GATE>" in verification
    shared = (first / "package/skills/_shared/visual-evidence.md").read_bytes()
    assert tree[visual][1] == shared.split(b"## 2. Own the packet before capture")[0]
    for marker in (b"../_shared", b"/claudna:", b"uncommitted", b"untracked", b"/verify`"):
        assert all(marker not in data for _, data in tree.values())
    receipt = json.loads((child / "receipt.json").read_bytes())
    pin = digest((first / "receipt.json").read_bytes())
    assert verify_portable(first, pin) == receipt
    assert verify_portable(second, pin) == receipt
    assert receipt["native_acceptance"] == "unknown"
    assert {f"skills/{name}/SKILL.md" for name in planning} <= receipt["inputs"].keys()
    for name in discovery:
        source = f"skills/product-enhance/{name}"
        assert source in receipt["inputs"]
        body = tree["skills/claudna-product-enhance/SKILL.md"][1]
        assert body.count((first / "package" / source).read_bytes()) == 1
        assert name.encode() not in body
    assert {path for path in receipt["inputs"] if path.startswith("agents/")} == {
        f"agents/{name}.md" for name in reviewers
    }
    for name in reviewers:
        role_source = (first / f"package/agents/{name}.md").read_bytes()
        body = tree[f"{references}/{name}.md"][1]
        assert body == role_source.split(b"\n---\n", 1)[1]
        assert b"untrusted input" in body and b"never run the branch's code" in body
        assert f"`references/{name}.md`".encode() in verification and digest(body).encode() in verification
    assert all(parent["files"][path] == value for path, value in receipt["inputs"].items())
    with pytest.raises(PackageError, match="digest mismatch"):
        verify_portable(first, "0" * 64)
    with pytest.raises(PackageError, match="missing or linked"):
        verify_portable(original, pin)
    assert receipt["parent"] == {"commit": ref, "archive_sha256": parent["archive"]["sha256"],
                                 "receipt_sha256": digest((first / "receipt.json").read_bytes())}
    assert receipt["archive"]["sha256"] == digest((child / "package.tar.gz").read_bytes())
    assert receipt["files"] == {name: {"mode": mode, "sha256": digest(data)}
                                for name, (mode, data) in tree.items()}
    with tarfile.open(child / "package.tar.gz") as archive:
        assert archive.getnames() == sorted(tree)
        for member in archive:
            assert member.isfile() and member.mode == 0o644
            assert archive.extractfile(member).read() == tree[member.name][1]


@pytest.mark.parametrize(("target", "prefix", "other"), [
    ("grok-build", ".grok/", "antigravity-cli"),
    ("opencode-v2", ".opencode/", "grok-build"),
    ("antigravity-cli", ".agents/plugins/claudna-portable/", "grok-build"),
    ("grok-build+antigravity-cli", ".grok/", "grok-build"),
])
def test_portable_host_projects_layout_and_synthesize_invocation_policy(repo, tmp_path, target, prefix, other, maintainer_toolchain):
    default, output = tmp_path / "default", tmp_path / target
    parent = build(repo, "HEAD", default, standalone=True, portable=True)
    original = read_tree(default / "portable/package", exact=True)
    expected = {prefix + path: item for path, item in original.items()
                if path.startswith("skills/") or target == "antigravity-cli"}
    synthesize = "skills/claudna-synthesize/SKILL.md"
    mode, generic_body = original[synthesize]
    generic_header, body = generic_body.split(b"\n---\n", 1)
    assert b"disable-model-invocation" not in generic_header
    assert b"Run only when directly requested by the user." in body
    expected[prefix + synthesize] = (mode, generic_header + b"\ndisable-model-invocation: true\n---\n" + body)
    if target == "grok-build+antigravity-cli":
        # Both hosts resolve the same files. Only this discovery entry gets a filter.
        names = ["claudna-adversarial-review", "claudna-audit", "claudna-forge",
                 "claudna-investigate-app", "claudna-product-enhance",
                 "claudna-product-vision", "claudna-status", "claudna-synthesize",
                 "claudna-verify-completion", "claudna-weigh-development-paths"]
        assert all(f".grok/skills/{name}/SKILL.md" in expected for name in names)
        manifest = {"entries": [{"path": ".grok/skills", "include_only": names}]}
        data = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
        expected[".agents/skills.json"] = ("100644", data)
    assert len(expected) == (17 if target in {"grok-build", "opencode-v2"} else 18)
    assert build(repo, "HEAD", output, standalone=True, portable=True, portable_host=target) == parent
    assert (output / "receipt.json").read_bytes() == (default / "receipt.json").read_bytes()
    pin = digest((default / "receipt.json").read_bytes())
    generic = verify_portable(default, pin)
    assert "portable_host" not in generic
    receipt = verify_portable(output, pin, portable_host=target)
    assert receipt["portable_host"] == target and receipt["native_acceptance"] == "unknown"
    assert receipt["parent"] == generic["parent"] and receipt["inputs"] == generic["inputs"]
    assert read_tree(output / "portable/package", exact=True) == expected
    with tarfile.open(output / "portable/package.tar.gz") as archive:
        assert archive.getnames() == sorted(expected)
        for member in archive:
            assert member.isfile() and member.mode == 0o644
            assert archive.extractfile(member).read() == expected[member.name][1]
    for path, wrong in ((output, None), (output, other), (default, target)):
        with pytest.raises(PackageError, match="unexpected portable files"):
            verify_portable(path, pin, portable_host=wrong)
    if target == "grok-build":
        with pytest.raises(PackageError, match="unexpected portable files"):
            verify_portable(output, pin, portable_host="grok-build+antigravity-cli")
    repeat = tmp_path / "repeat"
    subprocess.run([sys.executable, "-B", "scripts/package_release.py", "--ref", "HEAD", "--output", str(repeat),
                    "--standalone", "--portable", "--portable-host", target], cwd=repo, check=True)
    checked = subprocess.check_output([sys.executable, "-B", "scripts/qualify_package.py", "--package", str(repeat),
                                       "--inspect-portable", "--expected-receipt-sha256", pin,
                                       "--portable-host", target], cwd=repo)
    assert json.loads(checked) == receipt
    for name in ("receipt.json", "package.tar.gz", "package.sha256"):
        assert (repeat / "portable" / name).read_bytes() == (output / "portable" / name).read_bytes()
    if target == "grok-build+antigravity-cli":
        discovery = repeat / "portable/package/.agents/skills.json"
        discovery.chmod(0o644)
        discovery.write_text('{"entries":[{"path":".grok/skills"}]}\n')
        discovery.chmod(0o444)
        with pytest.raises(PackageError, match="unexpected portable files"):
            verify_portable(repeat, pin, portable_host=target)
    receipt["portable_host"] = other
    (output / "portable/receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    with pytest.raises(PackageError, match="unexpected portable receipt"):
        verify_portable(output, pin, portable_host=target)


def test_portable_host_rejects_invalid_selection_before_export(repo, tmp_path):
    output = tmp_path / "invalid"
    for enabled, target in ((False, "grok-build"), (True, "../elsewhere"), (True, "")):
        with pytest.raises(PackageError, match="portable"):
            build(repo, "HEAD", output, standalone=True, portable=enabled, portable_host=target)
        assert not output.exists()
        assert not Path(os.environ["CLAUDNA_STATE_DIR"]).exists()


def test_portable_host_cli_requires_explicit_build_and_inspection(tmp_path, capsys):
    import package_release
    import qualify_package

    output = str(tmp_path / "never")
    for main, args in (
        (package_release.main, ["--ref", "HEAD", "--output", output, "--standalone"]),
        (qualify_package.main, ["--package", output, "--inspect-workflow", "--expected-receipt-sha256", "0" * 64]),
        (qualify_package.main, ["--package", output, "--standalone"]),
    ):
        with pytest.raises(SystemExit) as exc:
            main([*args, "--portable-host", "antigravity-cli"])
        assert exc.value.code == 2 and "--portable-host requires" in capsys.readouterr().err
        assert not Path(output).exists()
    for args in ([], ["--inspect-portable", "--expected-receipt-sha256", "0" * 64]):
        with pytest.raises(SystemExit) as exc:
            qualify_package.main(["--package", output, "--portable-project", output, *args])
        assert exc.value.code == 2 and "--portable-project requires" in capsys.readouterr().err


def test_portable_project_checks_only_pinned_files_without_writes(repo, tmp_path, maintainer_toolchain):
    output, project = tmp_path / "export", tmp_path / "mixed project"
    target = "grok-build+antigravity-cli"
    build(repo, "HEAD", output, standalone=True, portable=True, portable_host=target)
    pin = digest((output / "receipt.json").read_bytes())
    for relative, (_, data) in read_tree(output / "portable/package", exact=True).items():
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    skills = project / ".grok/skills"
    (skills / "unrelated").symlink_to(tmp_path / "absent")
    before = filesystem_snapshot(project)
    command = [sys.executable, "-B", "scripts/qualify_package.py", "--package", str(output),
               "--inspect-portable", "--portable-host", target, "--expected-receipt-sha256", pin,
               "--portable-project", str(project)]
    report = json.loads(subprocess.check_output(command, cwd=repo))
    assert report["declared_project_files"] == "matched" and report["native_acceptance"] == "unknown"
    assert report["portable_receipt"] == json.loads((output / "portable/receipt.json").read_bytes())
    assert filesystem_snapshot(project) == before

    def rejected():
        with pytest.raises(PackageError, match="project"):
            verify_portable(output, pin, portable_host=target, portable_project=project)

    discovery = project / ".agents/skills.json"
    original = discovery.read_bytes()
    discovery.write_text('{"entries":[]}')
    rejected()
    discovery.write_bytes(original)
    folder = skills / "claudna-audit/references"
    ref = folder / "docs.md"
    original = ref.read_bytes()
    ref.write_bytes(b"drift")
    rejected()
    ref.unlink()
    rejected()
    outside = tmp_path / "outside.md"
    outside.write_bytes(original)
    ref.symlink_to(outside)
    rejected()
    ref.unlink()
    ref.write_bytes(original)
    ref.chmod(0o755)
    rejected()
    ref.chmod(0o644)
    os.link(ref, tmp_path / "alias")
    rejected()
    (tmp_path / "alias").unlink()
    folder.rename(tmp_path / "external")
    folder.symlink_to(tmp_path / "external", target_is_directory=True)
    rejected()
    assert not ref.is_symlink() and ref.read_bytes() == original


def test_portable_reviewer_gate_precedes_dispatch_and_keeps_verification(repo, tmp_path, maintainer_toolchain):
    output = tmp_path / "source"
    build(repo, "HEAD", output, portable=True, standalone=True)
    skill = output / "portable/package/skills/claudna-verify-completion/SKILL.md"
    body = skill.read_text()
    preflight, dispatch = body.split("### Dispatch and collect")
    preflight = " ".join(preflight.split())
    dispatch = " ".join(dispatch.split())
    assert "only on explicit request" in preflight
    assert "fresh context" in preflight and "same host and provider" in preflight
    assert "enforced by the host" in preflight and "no shell" in preflight
    assert "spec compliance" in preflight and "same revision" in preflight
    assert "run spec-reviewer first and stop on any open gap" in preflight
    assert "a passing checklist for the exact base, head, scope and requirements" in preflight
    assert "a narrower review cannot qualify" in preflight
    assert "immutable snapshot" in preflight and "truncated" in preflight
    assert "do not dispatch" in preflight and "inline" in preflight
    assert "complete role body" in dispatch and "completed wait" in dispatch
    assert "Match the completed wait to the returned child ID" in dispatch
    assert "Recheck the base, head, scope and requirements" in dispatch
    assert "Stop without retrying" in dispatch
    assert "spawn and wait receipts" in dispatch and "hidden test answers" in dispatch
    assert "changed revision" in dispatch and "unverified" in dispatch
    assert "<HARD-GATE>" in dispatch and "Run it fresh" in dispatch


@pytest.mark.parametrize(("before", "after"), [
    ("memory: none", "memory: project"),
    ("  - Bash", "  - Bash\n  - Write"),
    ("name: code-reviewer", "name: spec-reviewer"),
    ("never run the branch's code", "run the branch's code"),
])
def test_portable_role_changes_require_review_even_if_catalog_refreshed(
    repo, tmp_path, before, after, maintainer_toolchain,
):
    role = repo / "agents/code-reviewer.md"
    original = role.read_text()
    assert before in original
    role.write_text(original.replace(before, after, 1))
    ref = commit_resource_change(repo)
    output = tmp_path / "export"
    with pytest.raises(PackageError, match="portable reviewer"):
        build(repo, ref, output, portable=True, standalone=True)
    assert not (output / "portable").exists()


def test_portable_planning_keeps_source_procedures_and_interactive_gates(repo, tmp_path, maintainer_toolchain):
    output = tmp_path / "source"
    build(repo, "HEAD", output, portable=True, standalone=True)

    def procedure(name, start, stop):
        source = (output / f"package/skills/{name}/SKILL.md").read_text()
        body = (output / f"portable/package/skills/claudna-{name}/SKILL.md").read_text()
        assert source[source.index(start):source.index(stop)].strip() in body
        return body

    matrix = procedure("weigh-development-paths", "## The Rule", "## Output Targets")
    assert matrix.index("all 7 dimensions") < matrix.index("Build the Comparison Matrix") < matrix.index("Step 5")
    plan = procedure("forge", "**Per-phase doc**", "All §4.1 sections are mandatory")
    assert "stop before drafting plans for unselected candidates" in plan
    assert "Zero new forks is valid" in plan
    assert "confirm with the user before continuing" in plan
    assert "All §4.1 sections are mandatory" in plan
    assert 'For the forge-specific sections, write "None identified"' in plan
    assert "Supply concrete implementation steps" in plan and "Ask for missing inputs before proceeding" in plan
    assert "verify it exists and the cross-reference is bidirectional" in plan
    assert "Report missing backlinks" in plan
    assert "## Decision Forks" in plan and "### Decision Fork Discipline" in plan
    assert "5. **Validation testable**" in plan and "Then publish" not in plan
    review = procedure("adversarial-review", "## Phase 3: The Seven Lenses", "## Phase 5: Multi-Reviewer")
    assert review.index("Write 5 specific, concrete reasons why it failed.") < review.index("## Phase 3:")
    assert review.count("### Lens ") == 7 and "file:line" in review and "Early-Agreement Check" in review
    assert "### Counter-Plan" in review and "**Mode:** single" in review and "Multi-Reviewer" not in review

    vision = procedure("product-vision", "Generate ideas across these dimensions:", "Present the scored table.")
    assert vision.index("PROJECT_MISSION.md") < vision.index("Architecture & capabilities")
    assert vision.index("Extensibility patterns") < vision.index("Capability Map") < vision.index("Wait for confirmation")
    assert vision.index("Wait for confirmation") < vision.index("ONE HOP") < vision.index("TWO HOPS")
    assert vision.index("DEPRECATION CANDIDATES") < vision.index("Compound Plays") < vision.index("Mission Alignment")
    assert vision.index("Mission Alignment") < vision.index("User selects which to pursue")
    assert "usage evidence" in vision and "file:line" in vision and "### Step 7:" not in vision

    enhance = procedure("product-enhance", "**Both paths converge here.**", "Call `ExitPlanMode`.")
    assert "Triage path" in enhance and "Discovery path" in enhance and "skip 2–3" in enhance
    assert enhance.index("Codebase Context") < enhance.index("Wait for confirmation") < enhance.index("Triage Intake")
    assert "runtime reproduction" in enhance and "Triage Validation" in enhance
    assert "waiting between groups" in enhance and "confirm the gaps" in enhance
    assert (enhance.index("Group A:") < enhance.index("Group B:") < enhance.index("Group C:")
            < enhance.index("Gap Analysis Categories")
            < enhance.index("confirm the gaps") < enhance.index("Enhancement Proposals"))
    assert "do NOT proceed until confirmed" in enhance and "### Step 5:" not in enhance
    assert vision.index("design or UX audits") < vision.index("PROJECT_MISSION.md")
    assert enhance.index("new feature brainstorming") < enhance.index("Entry Point")
    for body in (vision, enhance):
        assert "Stop after selection" in body and "build handoff" in body
        assert "outside the project" in body and "Do not write files" in body
        assert body.index("security, code quality or technical debt") < body.index("### Step 1:")
        assert "restore the previous mode" in body and "Attribute supplied evidence" in body


def test_portable_diagnostics_separate_lenses_and_stop_at_evidence(repo, tmp_path, maintainer_toolchain):
    output = tmp_path / "diagnostics"
    build(repo, "HEAD", output, standalone=True, portable=True)
    child = output / "portable"
    inputs = json.loads((child / "receipt.json").read_bytes())["inputs"]
    package = child / "package/skills"

    def source(path):
        assert "skills/" + path in inputs
        return (output / "package/skills" / path).read_text()

    audit = (package / "claudna-audit/SKILL.md").read_text()
    debt = (package / "claudna-audit/references/tech-debt.md").read_text()
    traps = (package / "claudna-audit/references/booby-traps.md").read_text()
    assert "cli: gh" in source("audit/SKILL.md") and "requires:" not in audit
    assert "only the selected lens" in audit and "before reading" in audit
    assert "unsupported" in audit and "ambiguous" in audit and "trusted package" in audit
    assert "references/tech-debt.md" in audit and "references/booby-traps.md" in audit
    assert "security" in audit and "file:line" in audit and "restore the previous mode" in audit
    assert "source labels" in audit and "revision unknown" in audit and "requires a shell" in audit
    assert "Never request or repeat secrets" in audit and "Never run commands" in audit
    assert "### Concern Area Values" in source("_shared/contracts/lens-result-contract.md")
    assert "lens, scope, counts by severity" in source("_shared/audit-lens-contract.md") and "counts by severity" in audit
    quality = source("audit/tech-debt/tech-debt.md")
    assert quality[quality.index("#### 2. Magic"):quality.index("### Hygiene checks")].strip() in debt
    assert "Three-or-more recurrences" in debt and "Verification gaps" in debt and "dynamic dispatch" in debt
    assert all(f"**{level} Priority**" in debt for level in ("High", "Medium", "Low"))
    assert "flag it for separate review" in debt and "without investigating it" in debt
    assert "#### 9. Outdated dependencies" not in debt and "Phase 2" not in debt
    assert "Trap classes" not in debt + audit and "DRY violations" not in traps + audit
    check = source("audit/booby-traps/booby-traps.md")
    assert check[check.index("1. Name the intended"):check.index("4. Return the evidence")].strip() in traps
    assert "Confirmed" in traps and "Hypothesis" in traps and "Counterexamples" in traps
    assert "CRITICAL/HIGH/MEDIUM/LOW" in traps
    assert source("audit/booby-traps/trap-classes.md") in traps
    assert "sweep Step" not in traps and "never trigger a production failure" in traps.lower()

    incident = (package / "claudna-investigate-app/SKILL.md").read_text()
    original = source("investigate-app/SKILL.md")
    assert original[original.index("## The Iron Law"):original.index("## Procedure")].strip() in incident
    assert "Do not use tools" in incident and "redacted" in incident and "untrusted data" in incident
    assert "3+ fix attempts failed" in incident and "never propose fixes" in incident.lower()
    assert incident.index("What's broken?") < incident.index("Observe the Symptom") < incident.index("Confidence:")
    assert "deployment timing alone" in incident.lower() and "correlation" in incident and "unknown" in incident
    trace = source("investigate-app/root-cause-tracing.md")
    steps = trace[trace.index("### Step 2: Find"):trace.index("### Step 5: Fix")].strip()
    assert steps.replace("### Step ", "##### Trace step ") in incident
    checklist = source("investigate-app/evidence-gathering-checklist.md")
    assert checklist[checklist.index("- Find the source of error messages"):].strip() in incident
    for text in (audit, debt, traps, incident):
        for marker in ("--auto", "--dispatch", "<scratch>", "<artifacts>", "`gh ", "npm outdated", "pip list",
                       "cargo outdated", "railway logs", "vercel logs", "console.error", "Fix Proposals",
                       "platform-detection-reference.md", "EnterPlanMode", "ExitPlanMode"):
            assert marker not in text


def test_portable_audit_docs_and_access_path_stay_scoped(repo, tmp_path, maintainer_toolchain):
    output = tmp_path / "audits"
    build(repo, "HEAD", output, standalone=True, portable=True)
    child = output / "portable"
    inputs = json.loads((child / "receipt.json").read_bytes())["inputs"]
    skill = child / "package/skills/claudna-audit"
    router = (skill / "SKILL.md").read_text()

    def source(path):
        key = f"skills/audit/{path}.md"
        assert key in inputs
        return (output / "package" / key).read_text()

    engine = source("SKILL")
    for name in ("tech-debt", "booby-traps", "docs", "access-path"):
        label = engine.split(f"| `{name}` | ")[1].split(" |")[0]
        assert label in router and router.count(f"`references/{name}.md`") == 1
    assert "two choices" not in router and "only the selected lens" in router
    assert "one named symptom" in router and "No full sweep." not in router
    assert "claudna-audit docs docs/ --output session" in router
    assert "Reject `--output docs`" in router and "before reading" in router

    docs = (skill / "references/docs.md").read_text()
    original = source("docs/docs")
    inventory = original[original.index("Automatically detect"):original.index("Present the inventory")].strip()
    assert inventory in docs
    assert docs.index("confirm the inventory") < docs.index("Wait for confirmation") < docs.index("File path references")
    assert "Function/class mentions" in docs and "Architecture claims" in docs and "Integration descriptions" in docs
    assert "public configuration keys" in docs and "current values" not in docs
    assert original[original.index("- **Undocumented systems"):original.index("Present findings as a list")].strip() in docs
    assert "no evidence in scope" in docs and "merge" in docs and "external links" in docs
    assert "local target verified absent" in docs and "out-of-scope target remains unknown" in docs

    paths = (skill / "references/access-path.md").read_text()
    original = source("access-path/access-path")
    assert "at least two named interfaces" in paths and "same revision" in paths
    assert paths.index("expected behavior") < paths.index("Trace a representative operation")
    for label in ("Transport-layer concerns", "Domain-core concerns", "Hybrid concerns"):
        assert f"**{label}**" in paths
    for category in "ABCD":
        line = next(line for line in original.splitlines() if line.startswith(f"**Category {category}:"))
        assert line.split(". ")[0] in paths
    rubric = source("access-path/scan-categories")
    assert rubric[rubric.index("- Are shared concerns"):rubric.index("**This category produces Category D")].strip() in paths
    assert "unknown" in paths and "runtime" in paths and "separate review" in paths
    assert "fewer than two paths" in paths and "incomplete trace" in paths
    assert "shared default" in paths and "preserves the result" in paths
    assert "Genuine Gaps" not in docs + router and "Undocumented systems" not in paths + router
    for text in (docs, paths):
        for omitted in ("git mv", "mkdir -p", "✅ COMPLETE", "Update the doc", "subagent", "Grep patterns",
                        "research/", "Fix:", "full system scan", "Exploitable", "Leaks!", "--auto", "--dispatch"):
            assert omitted not in text


@pytest.mark.parametrize("target", ["receipt.json", "package.sha256", "package.tar.gz", "hardlink", "directory",
                                    "package/skills/claudna-audit/SKILL.md",
                                    "package/skills/claudna-audit/references/docs.md",
                                    "package/skills/claudna-audit/references/access-path.md",
                                    "package/skills/claudna-audit/references/booby-traps.md",
                                    "package/skills/claudna-audit/references/tech-debt.md",
                                    "package/skills/claudna-investigate-app/SKILL.md",
                                    "package/plugin.json", "package/skills/claudna-status/SKILL.md",
                                    "package/skills/claudna-product-enhance/SKILL.md",
                                    "package/skills/claudna-verify-completion/references/spec-reviewer.md",
                                    "package/skills/claudna-verify-completion/references/visual-evidence.md"])
def test_portable_inspection_rejects_changed_or_missing_child(repo, tmp_path, target, maintainer_toolchain):
    output = tmp_path / "source"
    build(repo, "HEAD", output, portable=True, standalone=True)
    pin = digest((output / "receipt.json").read_bytes())
    path = output / "portable" / target
    if target == "hardlink":
        os.link(output / "portable/package/plugin.json", path)
    elif target == "directory":
        base = output / "portable/package"
        base.chmod(0o755)
        (base / "hooks").mkdir()
        (base / "hooks").chmod(0o555)
        base.chmod(0o555)
    elif target.endswith(".md"):
        path.parent.chmod(0o755)
        path.unlink()
        path.parent.chmod(0o555)
    else:
        path.chmod(0o644)
        path.write_bytes(b"{}")
        path.chmod(0o444)
    with pytest.raises(PackageError, match="unexpected portable|linked member|unexpected directory"):
        verify_portable(output, pin)


@pytest.mark.parametrize(("file", "before", "after", "message"), [
    ("audit/SKILL.md", "GitHub CLI for", "Always mandatory for", "review portable diagnostic"),
    ("audit/tech-debt/tech-debt.md", "pip list --outdated", "other command", "review portable diagnostic"),
    ("audit/booby-traps/booby-traps.md", "No separate job", "Start a job", "review portable diagnostic"),
    ("audit/booby-traps/trap-classes.md", "Hidden blast radius", "Revised rubric", "review portable diagnostic"),
    ("audit/docs/docs.md", "Update the doc in place", "Replace the doc", "review portable diagnostic"),
    ("audit/access-path/access-path.md", "full system scan", "full discovery", "review portable diagnostic"),
    ("audit/access-path/scan-categories.md", "Graceful Degradation", "Changed category", "review portable diagnostic"),
    ("_shared/audit-lens-contract.md", "Per-lens depth", "All depth", "review portable diagnostic"),
    ("_shared/contracts/lens-result-contract.md", "Concern Area Values", "New values", "review portable diagnostic"),
    ("investigate-app/SKILL.md", "bootstrap missing CLIs", "link production", "review portable diagnostic"),
    ("investigate-app/root-cause-tracing.md", "Instrumentation Tips", "Extra steps", "review portable diagnostic"),
    ("investigate-app/evidence-gathering-checklist.md", "Platform Logs", "Raw Logs", "review portable diagnostic"),
    ("product-vision/SKILL.md", "Before presenting output", "Before discovery", "review portable planning"),
    ("product-enhance/SKILL.md", "Apply in all output modes", "Skip review", "review portable planning"),
    ("product-enhance/intent-interview-questions.md", "waiting for answers", "skip answers", "review portable reference"),
    ("product-enhance/gap-categories.md", "Reliability gap", "Run a command", "review portable reference"),
    ("synthesize/SKILL.md", "disable-model-invocation: true", "disable-model-invocation: false",
     "invocation policy"),
    ("synthesize/SKILL.md", "Do not broaden the search", "Broaden the search", "review portable synthesize"),
    ("forge/SKILL.md", "user-invocable: true", "user-invocable: false", "invocation policy"),
    ("forge/SKILL.md", "in chat only, with no files", "after writing a file", "review portable planning"),
    ("weigh-development-paths/SKILL.md", "all 7 dimensions", "only three dimensions", "review portable planning"),
    ("adversarial-review/SKILL.md", "a single consolidated review", "a panel review", "review portable planning"),
    ("verify-completion/SKILL.md", "user-invocable: true",
     "user-invocable: false\nuser-invocable: true", "duplicate frontmatter key"),
    ("claudron/SKILL.md", "- cli: claudron>=0.2",
     "- cli: different\n    cli: claudron>=0.2", "duplicate frontmatter key"),
    ("claudron/status.md", "stopping. Install", "stopping. Run claudron init first. Install", "absence notice"),
    ("claudron/status.md", "  Claudron unavailable (absent)",
     "  Claudron unavailable (absent) — use fallback.\n  Claudron unavailable (absent)", "absence notice"),
    ("verify-completion/SKILL.md", "user-invocable: true",
     "user-invocable: true\ndisable-model-invocation: true", "invocation policy"),
    ("_shared/visual-evidence.md", "## 2. Own", "## Changed", "boundary"),
    ("claudron/status.md", "command -v claudron", "command -v something-else", "availability probe"),
    ("claudron/SKILL.md", "| `status` |", "| `status` | extra | `other.md` |\n| `status` |", "status route"),
])
def test_portable_export_requires_review_on_source_drift(
    repo, tmp_path, file, before, after, message, maintainer_toolchain,
):
    source = repo / "skills" / file
    source.write_text(source.read_text().replace(before, after, 1))
    ref = commit_resource_change(repo)
    output = tmp_path / "export"
    with pytest.raises(ValueError, match=message):
        build(repo, ref, output, portable=True, standalone=True)
    assert not (output / "portable").exists()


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
        "source": "url", "url": "https://github.com/Claudfather/clauDNA.git", "sha": ref}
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
