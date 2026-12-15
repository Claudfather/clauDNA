"""Check installer guidance against a small, isolated plugin tree."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from check_configuration import check

ENTRY_POINTS = ("README.md", "AGENTS.md", "CLAUDE.md", "SETUP_GUIDE.md")
LINK = "[CONFIGURATION.md](CONFIGURATION.md)"
INTRO = f"Read {LINK} before installing.\n"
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
|:---|:---:|---:|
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
    table = reference.read_text()
    reference.write_text(f"{fence}md\n{table}{fence}\n\n" + table.replace("Enables the sample.", ""))
    assert check(repo) == ["plugin-hooks/sample.sh: add a CONFIGURATION.md row for CLAUDNA_SAMPLE"]


@pytest.mark.parametrize("prefix", [
    "| Setting | Default | Effect |\n",
    "|---|---|---|\n",
    "| Setting | Default | Effect |\n|---|---|\n",
    "| Setting | Default | Effect |\n|---|---|---|\n\n",
], ids=["missing-separator", "missing-header", "wrong-width", "detached"])
def test_only_rows_in_a_three_column_table_count(repo, prefix):
    reference = repo / "CONFIGURATION.md"
    reference.write_text(prefix + reference.read_text().split("\n", 2)[2])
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
    (repo / "skills/demo/SKILL.md").write_text('---\nname: demo\nargument-hint: "[--auto] [--more]"\n---\n')
    reference = repo / "CONFIGURATION.md"
    assert check(repo) == ["skills/demo/SKILL.md: add --more to the demo row in CONFIGURATION.md"]
    rows = reference.read_text().splitlines(keepends=True)
    rows.append("| [demo](skills/demo/SKILL.md) | `--more` | More. |\n")
    reference.write_text("".join(rows))
    assert check(repo) == []
    reference.write_text("".join(row for row in rows if "`--auto`" not in row))
    assert check(repo) == ["skills/demo/SKILL.md: add --auto to the demo row in CONFIGURATION.md"]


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
    "text", [
        "Read CONFIGURATION.md before installing.",
        "# Title\n## Installation\n" + INTRO,
        "<!-- " + INTRO + " -->",
        "\n" * 4 + "<!--\n" + INTRO + "\n\n-->\n",
        f"Read `{LINK}` before installing.",
        f"Read !{LINK} before installing.",
        f"```md\n{INTRO}```\n",
        "    " + INTRO,
        f"Read \\{LINK} before installing.",
        "\n" * 6 + f"Example ``\n{LINK}\n``",
    ],
    ids=["missing", "after-intro", "comment", "comment-lines-5-9", "inline-code", "image", "fenced",
         "indented", "escaped", "multiline-code"],
)
def test_installer_link_must_appear_near_the_top(repo, entry, text):
    (repo / entry).write_text(text)
    assert any(entry in error for error in check(repo))


@pytest.mark.parametrize("entry", ENTRY_POINTS)
def test_installer_link_cutoff_uses_physical_lines(repo, entry):
    prefix = "<!--\ncomment\n-->\n~~~md\nexample\n~~~\n\n"
    (repo / entry).write_text(prefix + "Read [`CONFIGURATION.md`](./CONFIGURATION.md).")
    assert check(repo) == []
    (repo / entry).write_text(prefix + "\n" + INTRO)
    assert any(entry in error for error in check(repo))
