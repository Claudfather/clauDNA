"""Installation Health's ``Vault`` row: where its state comes from, what it says and what it leaves alone.

The row is prose that a session carries out, so most of these read the text.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

import pytest

from claudna.package_support.doctor import diagnose

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from skill_checks import parse_frontmatter

SKILL = ROOT / "skills" / "using-claudna" / "SKILL.md"
ENGINE = (ROOT / "skills" / "_shared" / "claudron-engine.md").read_text(encoding="utf-8")


def vault_row() -> str:
    """The paragraph, its table and the sentence below it."""
    text = SKILL.read_text(encoding="utf-8")
    return text.split("**Vault row (default run, not with `--skill`).**", 1)[1].split("\nThe following sections are targeted follow-ups", 1)[0]


def answers() -> dict[str, list[str]]:
    """Verdict to the other cells of its line."""
    lines = [[cell.strip() for cell in line.strip("|").split("|")]
             for line in vault_row().splitlines() if line.startswith("|")]
    return {line[0]: line[1:] for line in lines[2:]}


def test_the_row_has_one_answer_for_each_verdict_of_the_shared_ladder():
    assert "`../_shared/claudron-engine.md` §1" in vault_row()
    ladder = ENGINE.split("## 1. The detection ladder", 1)[1].split("\n## ", 1)[0]
    assert set(answers()) == {"present-with-vault", "present-no-vault", "absent", "engine failure"}
    assert all(f"**{verdict}**" in ladder for verdict in answers())


def test_only_an_error_is_a_warning():
    assert {verdict: cells[0] for verdict, cells in answers().items()} == {
        "present-with-vault": "PASS", "present-no-vault": "INFO", "absent": "INFO", "engine failure": "WARN"}


def test_the_row_makes_no_vault_and_asks_for_no_new_permission():
    assert "print the next line for the user instead of running it" in vault_row()
    frontmatter, _body = parse_frontmatter(SKILL)
    assert "allowed-tools" not in frontmatter
    [declared] = frontmatter["requires"]
    assert declared["cli"] == "claudron" and declared["reason"].startswith("Optional")


def test_the_row_says_what_it_counts_whose_folder_may_be_migrated_and_when_it_was_not_checked():
    row = vault_row()
    assert "where N is `data.total_docs`" in answers()["present-with-vault"][1]
    assert "The next line is always the table's, also where the answer says that a folder looks like a vault" in row
    assert "only where the user knows the folder as their vault. For any other folder say: don't run it." in row
    assert "A probe that was not permitted makes the row `not checked`, INFO." in row


def test_the_lines_that_make_a_vault_are_the_readmes():
    [step] = re.findall(r"```bash\n(pipx install .*?)```", (ROOT / "README.md").read_text(encoding="utf-8"), re.S)
    install, make, address = step.splitlines()
    assert f"`{install}`" in answers()["absent"][2]
    assert f"`{make}`" in answers()["present-no-vault"][2]
    assert f"`{address}`" in answers()["present-no-vault"][2]


def test_the_row_names_the_export_line_from_contributing_for_a_projects_vault():
    assert answers()["present-no-vault"][2].endswith(
        ". For a project's own vault, type the `export` line from the project's CONTRIBUTING file in the terminal "
        "instead, before you start again")


def test_the_notice_for_a_missing_vault_leaves_the_row_out():
    notice = ENGINE.split("### 3.1 The standard degradation notice", 1)[1].split("\n## ", 1)[0]
    assert "`/claudna:using-claudna` is outside this rule" in notice


@pytest.mark.parametrize("host", ("claude-code", "codex"))
def test_the_package_doctor_looks_for_claudron_only_when_the_skill_is_named(host):
    def looks(skill):
        return [check["id"] for check in diagnose(host=host, skill=skill, env={"PATH": ""})["checks"]
                if "claudron" in check["id"]]

    assert looks(None) == []
    assert looks("using-claudna") == ["skill.cli.claudron"]
