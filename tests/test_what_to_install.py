"""`init-project` offers CONTRIBUTING a short part that says what a new colleague installs."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "init-project"
OPEN, CLOSE = "<!-- claudna-what-to-install -->", "<!-- /claudna-what-to-install -->"


def page() -> str:
    return (SKILL / "what-to-install.md").read_text(encoding="utf-8")


def flat() -> str:
    return " ".join(page().split())


def written() -> list[str]:
    """What can go into CONTRIBUTING: the part, and the vault section with and without an address."""
    blocks = re.findall(r"^````markdown\n(.*?)^````$", page(), re.M | re.S)
    assert len(blocks) == 3
    return blocks


def fenced(text: str) -> list[list[str]]:
    return [block.splitlines() for block in re.findall(r"^```(?:bash)?\n(.*?)^```$", text, re.M | re.S)]


def test_the_offer_comes_after_the_commit_question():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    step = text.split("\n### Step 8: What to install\n", 1)[1].split("\n---", 1)[0]
    assert "[what to install](what-to-install.md)" in step
    assert text.index("Want me to commit these files?") < text.index("### Step 8: What to install")


def test_the_install_lines_are_the_readmes():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    quick = readme.split("\n## Quick Start\n", 1)[1].split("\n### Cursor", 1)[0]
    part = written()[0]
    assert fenced(part) == [fenced(quick)[0]]
    for words in ("add `Claudfather/clauDNA`", "install `claudna@Claudfather`"):
        assert words in " ".join(readme.split()) and words in " ".join(part.split())


def test_the_part_names_one_check_and_what_it_prints():
    part = written()[0]
    for words in ("`claude plugin list`", "`claudna@Claudfather`", "`Status: ✔ enabled`"):
        assert words in part


def test_nothing_written_gets_old():
    for block in written():
        assert not re.search(r"\d+\.\d+|@v\d", block), block


def test_the_part_stands_between_two_marks():
    part = written()[0].strip().splitlines()
    assert part[0] == OPEN and part[-1] == CLOSE


def test_without_an_address_the_part_says_whom_to_ask():
    with_address, without = written()[1:]
    assert "<address>" in with_address
    assert "<address>" not in without and "ask the project's owner" in without


def test_the_address_is_asked_and_a_public_repository_gets_none():
    text = flat()
    assert "never guessed and never read from a setting, a file or the environment" in text
    assert "everyone who can read this repository can read it" in text
    assert "gh repo view --json nameWithOwner,visibility --jq '.nameWithOwner + \" \" + .visibility'" in page()
    assert "`PUBLIC`: don't ask for an address" in text
    assert "a password or a token" in text


def test_nothing_is_written_without_a_yes():
    text = flat()
    assert "With `--auto`, write nothing and ask nothing." in text
    assert "Only after a yes" in text
    assert "never stage or commit" in text
    assert "with Edit, never rewrite it with Write" in text
    assert "Any other state of the marks: change nothing" in text


def test_the_vault_lines_get_the_vault_and_point_at_it(tmp_path):
    vault, home = tmp_path / "shared vault", tmp_path / "home"
    home.mkdir()
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "init", "-q", str(vault)], check=True, env=env, timeout=30)
    [lines] = fenced(written()[1])
    for project in ("shop", "till"):  # a second project takes the part too
        script = "\n".join(lines).replace("<address>", str(vault)).replace("<project>", project)
        said = subprocess.run(["bash", "-euc", script + '\nprintf %s "$CLAUDRON_VAULT_PATH"'], check=True, env=env,
                              capture_output=True, text=True, timeout=30).stdout
        assert said == str(home / f"{project}-vault") and (home / f"{project}-vault" / ".git").is_dir()
    assert "`<project>` is the project's name with only letters, digits, `.`, `_` and `-`" in flat()


def test_somebody_with_a_vault_reads_how_to_keep_it_before_the_profile_line():
    part = " ".join(written()[1].split())
    words = ("If you already use a vault, leave your profile as it is and type the `export` line in the terminal "
             "before you start Claude Code for this project.")
    assert words in part and part.index(words) < part.index("in your shell profile too")


def test_the_question_begins_with_the_repository_that_was_read():
    assert 'Otherwise ask: "<repository> is <private or internal>. What address does a colleague clone' in flat()


def test_a_part_that_is_there_is_asked_about_as_a_replacement():
    text = flat()
    assert 'and where both marks are there once and in order "Replace the part in <path>?"' in text
    assert "With that question, name each line between the marks that the new part doesn't have." in text


def test_a_linked_file_or_folder_is_seen_and_left_as_it_is(tmp_path):
    assert ("Look with `ls -ld` at the file, or the new file's path, and at its folder. Where one of them is a link, "
            "leave the file as it is, say where the link points and show the part.") in flat()
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "CONTRIBUTING.md").write_text("Theirs.\n")
    (tmp_path / "CONTRIBUTING.md").symlink_to("elsewhere/CONTRIBUTING.md")
    (tmp_path / ".github").symlink_to("elsewhere")

    def listed(path: str) -> str:
        return subprocess.run(["ls", "-ld", path], cwd=tmp_path, check=True, capture_output=True, text=True,
                              timeout=30).stdout

    assert " -> " in listed("CONTRIBUTING.md") and " -> " in listed(".github")
    assert " -> " not in listed(".github/CONTRIBUTING.md")  # so the folder is looked at too


def test_the_contributing_file_is_looked_for_in_small_letters_too():
    which = page().split("\n## Which file\n", 1)[1].split("\n## ", 1)[0]
    assert "`contributing.md`" in which
