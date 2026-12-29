"""Keep explicit developer-preference scope and outcome guidance connected."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def test_global_preferences_are_explicit_and_host_owned():
    init = read("skills/init/SKILL.md")
    global_mode = init.split("## Global developer preferences", 1)[1].split("## Codex project target", 1)[0]
    for term in ("global show", "global update", "global sync", "~/.claude/CLAUDE.md",
                 "~/.codex/AGENTS.md", "read-only", "explicitly", "preserve", "never"):
        assert term.lower() in global_mode.lower(), term
    assert "Do not modify permissions" in global_mode
    assert "skip the project procedure" in global_mode


def test_project_context_reuses_authoritative_docs():
    init = read("skills/init/SKILL.md")
    guidance = read("skills/_shared/project-principles.md")
    for doc in ("PROJECT_MISSION.md", "PRODUCT.md", "DESIGN.md", "SECURITY.md"):
        assert doc in guidance
    for skill in ("init", "deliver", "build", "forge", "product-vision"):
        assert "project-principles.md" in read(f"skills/{skill}/SKILL.md")
    assert "do not create duplicate" in guidance
    assert "does not relax" in guidance


def test_optimization_and_explanation_do_not_become_new_gates():
    deliver = read("skills/deliver/SKILL.md")
    qa = read("skills/qa/SKILL.md")
    visual = read("skills/_shared/visual-evidence.md")
    assert "comparable baseline" in deliver and "target metric" in deliver
    assert "required checks" in deliver and "temporary machinery" in deliver.lower()
    assert "target metric" in qa and "comparable baseline" in qa
    assert "no new gate" in visual and "explanatory" in visual

def test_init_is_the_only_canonical_setup_skill():
    import json

    assert (ROOT / "skills/init/SKILL.md").is_file()
    retired = "init-project"
    assert retired in read("scripts/removed-skills.txt").splitlines()
    assert not (ROOT / "skills" / retired).exists()
    for host in ("codex", "cursor"):
        manifest = json.loads(read(f".{host}-plugin/plugin.json"))
        paths = manifest["skills"]
        assert any(p.rstrip("/") == "./skills/init" for p in paths)
        assert not any(retired in p for p in paths)
