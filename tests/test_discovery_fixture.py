"""Discovery probes may project workflows, never enable a host or alter a package."""

import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import discovery_fixture as probe  # noqa: E402


@pytest.mark.parametrize(("host", "base"), [
    ("grok-build", ".grok/plugins/claudna"),
    ("antigravity-cli", ".agents/plugins/claudna"),
    ("muse-code", ".agents"),
])
def test_discovery_fixture(host, base):
    files = probe.discovery_files(ROOT, host)
    catalog = json.loads((ROOT / "lib/claudna/package_support/catalog.json").read_text())
    expected = set.intersection(*(set(h["skills"]) for h in catalog["hosts"].values()))
    assert {"build", "deliver", "polish", "ship"} <= expected
    assert "build-all" not in expected
    projected = {path.removeprefix(base + "/"): content for path, content in files.items()}
    if host != "muse-code":
        manifest = json.loads(projected.pop("plugin.json"))
        assert manifest["version"] == catalog["package_version"]
        assert manifest["name"] == "claudna"
        assert set(manifest) <= {"name", "version", "description", "$schema"}
    if host == "antigravity-cli":
        for name in expected:
            prefix = f"skills/{name}/"
            entry = projected[prefix + "SKILL.md"]
            original = (ROOT / prefix / "SKILL.md").read_bytes()
            if len(original.partition(b"\n---\n")[2]) <= 24_000:
                assert entry == original
                continue
            assert b"workflow.md" in entry and len(entry) < 24000
            header, _, _ = entry.partition(b"\n---\n")
            projected[prefix + "SKILL.md"] = header + b"\n---\n" + projected.pop(prefix + "workflow.md")
    assert projected == {
        path: (ROOT / path).read_bytes()
        for path in catalog["sources"]
        if path.startswith("skills/") and path.split("/")[1] in expected | {"_shared"}
    }


def test_grok_can_inspect_delegate_without_changing_any_shipped_selection():
    base = ".grok/plugins/claudna/"
    files = probe.discovery_files(ROOT, "grok-build", skill="delegate")
    expected = {"skills/delegate/SKILL.md", "skills/delegate/native-clis.md"}
    assert {path.removeprefix(base) for path in files
            if not path.startswith(base + "skills/_shared/")} == expected | {"plugin.json"}
    for path in expected:
        assert files[base + path] == (ROOT / path).read_bytes()
    assert "hooks" not in json.loads(files[base + "plugin.json"])
    assert base + "skills/delegate/SKILL.md" not in probe.discovery_files(ROOT, "grok-build")


def test_single_workflow_with_companion_and_no_unrelated_skills():
    files = probe.discovery_files(ROOT, "muse-code", skill="claudron")
    assert ".agents/skills/claudron/SKILL.md" in files
    assert ".agents/skills/_shared/claudron-engine.md" in files
    assert all(p.startswith((".agents/skills/claudron/", ".agents/skills/_shared/")) for p in files)


@pytest.mark.parametrize(("host", "skill"), [
    ("muse-desktop", None), ("grok-bot", None), ("codex", None),
    ("grok-build", "../delegate"), ("grok-build", "promotion-intake"),
    ("muse-code", "delegate"), ("antigravity-cli", "delegate"), ("antigravity-cli", "promotion-intake"),
])
def test_unsupported_targets_and_exclusions_are_rejected(host, skill):
    with pytest.raises(ValueError):
        probe.discovery_files(ROOT, host, skill=skill)


def test_antigravity_boundary_and_collision():
    path = "skills/test/SKILL.md"
    source = b"---\nname: test\n---\n" + b"x" * 24000
    files = {path: source}
    probe.split_long_entries(files)
    assert files == {path: source}
    files[path] += b"x"
    files["skills/test/workflow.md"] = b"companion"
    with pytest.raises(ValueError, match="collision"):
        probe.split_long_entries(files)


def test_status_projection_has_one_inert_entry_and_exact_companions():
    files = probe.status_files(ROOT)
    assert set(files) == {
        "claudna-status/SKILL.md", "claudna-status/status.md",
        *{f"_shared/{name}.md" for name in (
            "claudron-engine", "infra-cli-contract", "documentation-standard", "orchestration-guide")},
    }
    assert b"name: claudna-status\n" in files["claudna-status/SKILL.md"]
    assert b"Stop" in files["claudna-status/SKILL.md"]
    assert b"allowed-tools" not in files["claudna-status/SKILL.md"]
    assert files["claudna-status/status.md"] == (ROOT / "skills/claudron/status.md").read_bytes()
    for name in files:
        if name.startswith("_shared/"):
            assert files[name] == (ROOT / "skills" / name).read_bytes()


def test_ambiguous_status_route_and_target_collisions_fail(tmp_path, monkeypatch):
    router = tmp_path / "skills/claudron/SKILL.md"
    router.parent.mkdir(parents=True)
    row = "| `status` | Health | `status.md` |\n"
    for text in ("", row * 2, row.replace("status.md", "doctor.md")):
        router.write_text(text)
        with pytest.raises(ValueError, match="status route"):
            probe.status_files(tmp_path)
    monkeypatch.setitem(probe.STATUS_SOURCES, "skills/claudron/doctor.md", "Claudna-status/Skill.md")
    with pytest.raises(ValueError, match="collision"):
        probe.status_files(ROOT)


@pytest.mark.parametrize(("surface", "directory", "manifest"), [
    ("grok-build-cli-personal", ".grok/skills", None),
    ("muse-code-personal", ".agents/skills", None),
    ("gemini-cli-personal", ".gemini/skills", None),
    ("antigravity-cli-plugin", ".gemini/config/plugins/claudna", "plugin.json"),
    ("gemini-cli-extension", ".gemini/extensions/claudna", "gemini-extension.json"),
])
def test_status_layouts_keep_identical_resources_and_distinct_evidence(surface, directory, manifest):
    files, sources = probe.status_projection(ROOT, surface)
    assert probe.STATUS_ROOTS[surface] == directory
    prefix = "skills/" if manifest else ""
    if manifest:
        metadata = json.loads(files.pop(manifest))
        assert metadata["name"] == "claudna"
        assert metadata["version"] == probe.load(ROOT)["package_version"]
        assert set(metadata) <= {"name", "version", "description", "$schema"}
        assert ("$schema" in metadata) == (surface == "antigravity-cli-plugin")
    assert files == {prefix + name: data for name, data in probe.status_files(ROOT).items()}
    assert sources == {name: prefix + target for name, target in probe.STATUS_SOURCES.items()}


@pytest.mark.parametrize("surface", ["grok-bot", "muse-desktop", "gemini", "codex"])
def test_unsupported_status_layout_has_no_default(surface):
    with pytest.raises(ValueError, match="surface"):
        probe.status_projection(ROOT, surface)
