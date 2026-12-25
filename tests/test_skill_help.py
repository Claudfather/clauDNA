"""`--help` answers from a file beside the skill, and that file matches the skill's options."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from check_configuration import check

# Written out rather than imported: a change to the wording should be deliberate.
HELP_LINE = (
    "**Help:** If the arguments are `--help`, alone or with only this skill's own verbs and options, "
    "read [help.md](./help.md), reply with it as written and stop. Start nothing."
)
CODEX = "> **Codex:** Read the tool mapping.\n"
READ = "Read(//**/skills/demo/help.md)"
SKILL = (f'---\nname: demo\nargument-hint: "[--auto]"\nallowed-tools:\n  - \'{READ}\'\n---\n\n'
         f"# Demo\n\n{HELP_LINE}\n\n{CODEX}")
HELP = """\
# /claudna:demo

## Options

| Option | Default | Values | What it does |
|---|---|---|---|
| `--auto` | off | flag | Runs unattended. |
| `--limit` | not set | number | Stops there. |

## Examples

```
/claudna:demo
/claudna:demo --auto
```
"""


@pytest.fixture
def repo(tmp_path):
    for name in ("README.md", "AGENTS.md", "CLAUDE.md", "SETUP_GUIDE.md"):
        (tmp_path / name).write_text("Read [CONFIGURATION.md](CONFIGURATION.md).\n")
    (tmp_path / "CONFIGURATION.md").write_text("""\
| Setting | Default | Effect |
|---|---|---|
| `autoMemoryDirectory` | Default | Selects memory. |

| Skill | Switches | Effect |
|---|---|---|
| [demo](skills/demo/SKILL.md) | `--auto` `--limit` | Choose. |
""")
    (tmp_path / "project-template/.claude").mkdir(parents=True)
    (tmp_path / "project-template/.claude/settings.json").write_text("{}")
    (tmp_path / "skills/demo").mkdir(parents=True)
    (tmp_path / "skills/demo/SKILL.md").write_text(SKILL)
    (tmp_path / "skills/demo/help.md").write_text(HELP)
    return tmp_path


def change(repo, name, old, new):
    path = repo / "skills/demo" / name
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))
    return check(repo)


@pytest.mark.parametrize("name", ["deliver", "polish", "session", "capture", "qa"])
def test_skill_answers_help_before_any_other_instruction(name):
    skill = ROOT / "skills" / name
    body = skill.joinpath("SKILL.md").read_text().split("\n---\n", 1)[1]
    lines = [line for line in body.splitlines() if line]
    assert lines[1] == HELP_LINE, "the help line comes straight after the title"
    assert lines.count(HELP_LINE) == 1
    assert skill.joinpath("help.md").read_text().startswith(f"# /claudna:{name}\n")


def test_the_repository_passes_the_check():
    assert check(ROOT) == []


def test_matching_help_passes(repo):
    assert check(repo) == []


@pytest.mark.parametrize("row", [
    "| `--limit` | not set | number | Stops there. |\n",
    "| `--auto` | off | flag | Runs unattended. |\n",  # still shown in an example
], ids=["configuration-option", "option-only-in-an-example"])
def test_option_without_help_is_named(repo, row):
    flag = row.split("`")[1]
    assert change(repo, "help.md", row, "") == [
        f"skills/demo/help.md: add an Options row for {flag} to the demo help"
    ]


def test_unknown_option_is_named(repo):
    assert change(repo, "help.md", "/claudna:demo --auto", "/claudna:demo --fast") == [
        "skills/demo/help.md: the demo help names unknown option --fast"
    ]


def test_help_line_below_the_codex_line_fails(repo):
    assert change(repo, "SKILL.md", f"{HELP_LINE}\n\n{CODEX}", f"{CODEX}\n{HELP_LINE}\n") == [
        "skills/demo/SKILL.md: move the demo help line above the Codex line"
    ]


@pytest.mark.parametrize("replacement", [
    "",
    f"{HELP_LINE}\n\n{HELP_LINE}",
    f"<!-- {HELP_LINE} -->",
], ids=["absent", "twice", "commented-out"])
def test_help_file_needs_the_line_once(repo, replacement):
    assert change(repo, "SKILL.md", HELP_LINE, replacement) == [
        "skills/demo/SKILL.md: demo needs the help line exactly once"
    ]


def test_reading_the_help_is_pre_approved(repo):
    assert change(repo, "SKILL.md", f"allowed-tools:\n  - '{READ}'\n", "") == [
        f"skills/demo/SKILL.md: add '{READ}' to the demo allowed-tools"
    ]


@pytest.mark.parametrize("allowed", ["Read", "Bash(git status *), Read", '"Read(*)"'])
def test_a_skill_that_may_already_read_needs_nothing_more(repo, allowed):
    assert change(repo, "SKILL.md", f"allowed-tools:\n  - '{READ}'\n", f"allowed-tools: {allowed}\n") == []


def test_help_line_needs_the_file(repo):
    (repo / "skills/demo/help.md").unlink()
    assert check(repo) == ["skills/demo/SKILL.md: demo has the help line but no help.md"]


@pytest.mark.parametrize("old,new", [
    ("/claudna:demo\n/claudna:demo --auto\n", "/claudna:demo --auto\n"),
    ("/claudna:demo --auto\n", "/claudna:demo --auto\n/claudna:demo\n/claudna:demo\n"),
    ("/claudna:demo --auto", "/claudna:other --auto"),
], ids=["one", "four", "another-skill"])
def test_examples_are_two_or_three_calls_of_the_skill(repo, old, new):
    assert change(repo, "help.md", old, new) == [
        "skills/demo/help.md: demo needs two or three examples, each starting with /claudna:demo"
    ]
