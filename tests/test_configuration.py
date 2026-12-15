"""Check installer guidance against a small, isolated plugin tree."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from check_configuration import check

ENTRY_POINTS = ("README.md", "AGENTS.md", "CLAUDE.md", "SETUP_GUIDE.md")
INTRO = "Read [CONFIGURATION.md](CONFIGURATION.md) before installing.\n"
TEMPLATE = "project-template/.claude/settings.json"


@pytest.fixture
def repo(tmp_path):
    for name in ENTRY_POINTS:
        (tmp_path / name).write_text(INTRO)
    (tmp_path / "CONFIGURATION.md").write_text("""\
| Setting | Default | Effect |
|---|---|---|
| `CLAUDNA_SAMPLE` | Off | Enables the sample. |
| `autoMemoryDirectory` | Default | Selects memory. |
| `permissions.allow` | Empty | Allows listed commands. |

| Skill | Switches | Effect |
|---|---|---|
| [demo](skills/demo/SKILL.md) | `--auto` | Runs unattended. |
""")
    (tmp_path / TEMPLATE).parent.mkdir(parents=True)
    (tmp_path / TEMPLATE).write_text('{"permissions": {"allow": []}}')
    (tmp_path / "plugin-hooks").mkdir()
    (tmp_path / "plugin-hooks/sample.sh").write_text('echo "$CLAUDNA_SAMPLE $CLAUDNA_SESSION_CHILD"\n')
    (tmp_path / "skills/demo").mkdir(parents=True)
    (tmp_path / "skills/demo/SKILL.md").write_text('---\nname: demo\nargument-hint: "[--auto]"\n---\n')
    return tmp_path


def test_internal_child_marker_needs_no_row(repo):
    (repo / "SETUP_GUIDE.md").write_text(INTRO + "Children run with `CLAUDNA_SESSION_CHILD=1`.")
    assert check(repo) == []


def test_install_environment_assignment_needs_a_row(repo):
    (repo / "README.md").write_text(INTRO + "`HOST_SYNC_PLUGINS=1`\n")
    assert any("HOST_SYNC_PLUGINS" in error for error in check(repo))


@pytest.mark.parametrize("fence", ["```", "~~~"])
def test_example_or_incomplete_row_does_not_replace_a_control(repo, fence):
    reference = repo / "CONFIGURATION.md"
    reference.write_text(f"{fence}md\n| `CLAUDNA_SAMPLE` | Off | Example |\n{fence}\n| `CLAUDNA_SAMPLE` | Off | |\n")
    assert any("CLAUDNA_SAMPLE" in error for error in check(repo))


def test_removed_control_leaves_an_obsolete_row(repo):
    (repo / "plugin-hooks/sample.sh").unlink()
    (repo / "SETUP_GUIDE.md").write_text(INTRO + "`CLAUDNA_SAMPLE=1`\n")
    (repo / "scripts").mkdir()
    (repo / "scripts/qualify_package.py").write_text('env = {"CLAUDNA_SAMPLE": "1"}\n')
    assert any("CLAUDNA_SAMPLE" in error for error in check(repo))


@pytest.mark.parametrize("source,content", [
    ("plugin-hooks/new.sh", 'echo "${CLAUDNA_EXTRA:-0}"'),
    ("scripts/user_command.py", 'import os\nos.getenv("CLAUDNA_EXTRA")'),
    ("lib/claudna/new.py", 'import os\nos.getenv("CLAUDNA_EXTRA")'),
    ("skills/demo/usage.md", "Set `CLAUDNA_EXTRA` to enable this mode."),
])
def test_new_setting_needs_a_row_even_when_mentioned_in_prose(repo, source, content):
    path = repo / source
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    reference = repo / "CONFIGURATION.md"
    text = "See `CLAUDNA_EXTRA` below.\n\n" + reference.read_text()
    reference.write_text(text)
    assert any("CLAUDNA_EXTRA" in error for error in check(repo))
    reference.write_text(text.replace("`CLAUDNA_SAMPLE`", "`CLAUDNA_SAMPLE`, `CLAUDNA_EXTRA`"))
    assert check(repo) == []


def test_flag_documented_for_another_skill_does_not_count(repo):
    (repo / "skills/other").mkdir()
    (repo / "skills/other/SKILL.md").write_text('---\nname: other\nargument-hint: "[--auto]"\n---\n')
    assert any("other" in error and "--auto" in error for error in check(repo))


def test_skill_switches_can_span_rows(repo):
    reference = repo / "CONFIGURATION.md"
    reference.write_text(reference.read_text() + "| [demo](skills/demo/SKILL.md) | `--more` | More. |\n")
    assert check(repo) == []


def test_skill_requires_environment_variable_needs_a_row(repo):
    skill = repo / "skills/demo/SKILL.md"
    skill.write_text("---\nname: demo\nrequires:\n  - env: DEMO_REGION\n---\n")
    assert any("DEMO_REGION" in error for error in check(repo))


@pytest.mark.parametrize("source", [TEMPLATE, "SETUP_GUIDE.md"])
def test_nested_settings_need_their_own_entry(repo, source):
    settings = '{"permissions": {"allow": [], "deny": []}}'
    if source == "SETUP_GUIDE.md":
        settings = f"{INTRO}\n```json\n{settings}\n```\n"
    (repo / source).write_text(settings)
    assert any("permissions.deny" in error for error in check(repo))


@pytest.mark.parametrize("entry", ENTRY_POINTS)
@pytest.mark.parametrize(
    "text", ["Read CONFIGURATION.md before installing.", "Install first.\n" * 20 + INTRO,
             "# Title\n## Installation\n" + INTRO, "<!-- " + INTRO + " -->"],
    ids=["missing-link", "late-link", "after-intro", "hidden-link"],
)
def test_installer_link_must_appear_near_the_top(repo, entry, text):
    (repo / entry).write_text(text)
    assert any(entry in error for error in check(repo))
