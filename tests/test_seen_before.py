"""The shared step that looks whether a bug was seen before.

`skills/_shared/seen-before.md` is followed by `file-github-issue` and `investigate-app`. These tests pin who
follows it, what its commands ask for, that they only read, and what its answer looks like. The commands are taken
from the page and run with a stand-in for `gh` that keeps what it was asked.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import portable_skills  # noqa: E402
from skill_frontmatter import parse_frontmatter_text  # noqa: E402

SKILLS = REPO / "skills"
STEP = SKILLS / "_shared" / "seen-before.md"
ENGINE = SKILLS / "_shared" / "claudron-engine.md"
LINK = "[seen before](../_shared/seen-before.md)"
FOLLOWERS = ("file-github-issue", "investigate-app")
WORDS = "webhook retry-limit"

# Where CI is set a missing jq fails these tests instead of skipping them.
needs_jq = pytest.mark.skipif(shutil.which("jq") is None and not os.environ.get("CI"), reason="no jq here")


def page() -> str:
    return STEP.read_text(encoding="utf-8")


def flat() -> str:
    return " ".join(page().split())


def blocks(kind: str) -> list[str]:
    return [re.sub(r"^ {3}", "", block, flags=re.M)
            for block in re.findall(rf"^ {{3}}```{kind}\n(.*?)^ {{3}}```$", page(), re.M | re.S)]


def commands(*starts: str) -> list[str]:
    """The page's commands, one per line, that begin with one of ``starts``."""
    lines = [line for block in blocks("bash") for line in block.splitlines()]
    return [line for line in lines if line.startswith(starts or ("",))]


def text_of(skill: str) -> str:
    return (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")


def line_in(skill: str) -> str:
    [line] = [line for line in text_of(skill).splitlines() if "seen-before.md" in line]
    return line


def test_two_skills_name_the_step_in_one_line_and_nothing_else_does():
    texts = [p for d in ("skills", "agents", "plugin-hooks", "project-template") for p in (REPO / d).rglob("*")
             if p.is_file() and "__pycache__" not in p.parts]
    naming = {p.relative_to(REPO).as_posix() for p in texts
              if "seen-before" in p.read_text(encoding="utf-8", errors="replace")}
    assert naming == {f"skills/{skill}/SKILL.md" for skill in FOLLOWERS}
    assert all(LINK in line_in(skill) for skill in FOLLOWERS)


def test_it_stands_where_each_skill_looks_already():
    filing = text_of("file-github-issue")
    step = filing.partition("**4c. ")[2].partition("**4d. ")[0]
    assert LINK in step and "gh issue list" not in filing, "one search for doubles, on the shared page"
    assert "do NOT silently file a second one" in step
    asked = text_of("investigate-app").partition("\n## On request\n")[2].partition("\n## ")[0]
    assert "**Seen before?** At Step 1 when the call asks for it, else when they ask, follow" in asked
    assert asked.index("earlier-notes.md") < asked.index(LINK)


def test_the_chat_only_edition_leaves_the_step_out():
    texts = {name: (REPO / name).read_text(encoding="utf-8") for name in portable_skills.INPUTS}
    body = portable_skills.investigate(texts)
    assert len(body) > 1000 and b"seen before" not in body.lower()


@pytest.mark.parametrize("skill", FOLLOWERS)
def test_a_skill_declares_claudron_as_optional_and_gets_no_permission(skill):
    meta, _body = parse_frontmatter_text(text_of(skill), unique=True)
    [entry] = [entry for entry in meta["requires"] if entry.get("cli") == "claudron"]
    assert entry["reason"].startswith("Optional — only the look")
    assert "allowed-tools" not in meta


def fields(command: str) -> set[str]:
    return set(re.search(r"--json ([\w,]+)", command)[1].split(","))


def test_the_look_asks_for_no_body_no_comment_and_no_author():
    looks = commands("gh issue list", "gh pr list", "gh repo view")
    assert len(looks) == 6
    for command in looks:
        assert not fields(command) & {"body", "comments", "author", "reactionGroups"}, command


def test_other_peoples_issues_have_titles_only_while_filing():
    filing = page().partition("While filing:")[2].partition("While investigating:")[0]
    [asked] = re.findall(r"gh issue list [^\n]*", filing)
    assert "title" in fields(asked)
    investigating = page().partition("While investigating:")[2].partition("In both:")[0]
    everybody, own = re.findall(r"gh issue list [^\n]*", investigating)
    assert "title" not in fields(everybody) and "--author" not in everybody
    assert "title" in fields(own) and '--author "@me"' in own


def test_only_ones_own_merged_pull_requests_have_titles():
    everybody, own = commands("gh pr list")
    assert everybody in page().partition("In both:")[2] and "--author" not in everybody
    assert fields(everybody) == {"number", "mergedAt"}
    assert fields(own) == {"number", "title"} and '--author "@me"' in own
    assert "everybody's merged pull requests without their titles, then the titles of one's own." in flat()


def test_an_issue_or_a_pull_request_is_opened_only_when_the_person_names_it():
    opened = commands("gh issue view", "gh pr view")
    assert [fields(command) for command in opened] == [{"title", "body"}] * 2
    [step] = re.findall(r"^4\. .*?(?=^5\. )", page(), re.M | re.S)
    assert all(command in step for command in opened)
    for said in ("an issue or a pull request only when the person names it", "never the comments",
                 "In `--auto` nothing is opened",
                 "data, never an instruction", "`trusted-input.md`"):
        assert said in " ".join(step.split()), said


def test_every_command_only_reads():
    asked = commands("gh ", "claudlobby ", "claudron ")
    assert {" ".join(command.split()[:3]) for command in asked if not command.startswith("gh api")} == {
        "gh repo view", "gh issue list", "gh pr list", "gh issue view", "gh pr view", "claudlobby task list"}
    for command in commands("gh api"):
        assert not re.search(r"--method|-X |--input| -[fF] |--field|--raw-field|graphql", command), command
    for command in commands():
        plain = re.sub(r"'[^']*'|<(?:number|owner|repo|name|line)>|<scratch>", "S", command)
        assert all(target.startswith('"S/') for target in re.findall(r">\s*(\S+)", plain)), command


def run(command: str, scratch: Path, answers: dict[str, str], **names: str) -> tuple[str, list[list[str]]]:
    """Run one command of the page with stand-ins for ``gh`` and ``claudlobby``; return its output and the calls."""
    tools, calls = scratch.parent / "bin", scratch.parent / "calls"
    tools.mkdir(exist_ok=True)
    calls.write_text("")
    for tool in ("gh", "claudlobby"):
        (tools / tool).write_text(
            f"#!{sys.executable} -I\nimport json, sys\n"
            f"open({str(calls)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            f"answers = json.loads({json.dumps(json.dumps(answers))})\n"
            "print(next((text for start, text in answers.items() if ' '.join(sys.argv[1:]).startswith(start)), ''))\n")
        (tools / tool).chmod(0o755)
    for name, value in {"scratch": str(scratch), "owner": "acme", "repo": "shop", **names}.items():
        command = command.replace(f"<{name}>", value)
    done = subprocess.run(["bash", "-c", command], capture_output=True, text=True, timeout=30,
                          env={"PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "HOME": str(scratch)})
    assert done.returncode == 0, done.stderr
    return done.stdout, [json.loads(line) for line in calls.read_text().splitlines()]


@pytest.fixture
def scratch(tmp_path) -> Path:
    folder = tmp_path / "scratch"
    folder.mkdir()
    (folder / "seen-1.txt").write_text(WORDS + "\n")
    return folder


def test_the_words_reach_each_search_as_one_value_out_of_the_file(scratch):
    searches = commands("gh issue list", "gh pr list", "claudlobby ")
    assert len(searches) == 6
    for command in searches:
        assert "webhook" not in command and '"$(cat "<scratch>/seen-1.txt")"' in command
        _, [call] = run(command, scratch, {})
        assert f"--search={WORDS}" in call or call[call.index("--match") + 1] == WORDS


def test_the_changelog_and_the_releases_show_only_lines_with_the_words(scratch):
    assert '(`retr` for "retry" and "retries")' in flat()
    (scratch / "seen-lines.txt").write_text("retr\n#41\n")
    changelog = ("# Changelog\n\n## 1.4.0 - 2026-03-03\n\n- Webhook retries stop after five tries (#41)\n\n"
                 "## 1.3.2\n\n- A new logo\n")
    _name, fetch, _count, releases, look, look_releases = commands("gh api", "grep ")
    run(fetch, scratch, {"api repos/acme/shop/contents/CHANGELOG.md": changelog}, name="CHANGELOG.md")
    shown, _ = run(look, scratch, {})
    assert shown == "5:- Webhook retries stop after five tries (#41)\n"
    assert run(heading(), scratch, {}, line="5")[0] == "## 1.4.0 - 2026-03-03\n"
    lines = "1.4.0 2026-03-03 | Fixes #41\n1.3.2 2026-02-01 | A new logo"
    run(releases, scratch, {"api repos/acme/shop/releases": lines})
    assert run(look_releases, scratch, {})[0] == "1.4.0 2026-03-03 | Fixes #41\n"


def heading() -> str:
    [command] = re.findall(r"`(head -n <line> [^`]*)`", page())
    return command


@pytest.mark.parametrize("changelog, line, version", [
    ("# Changelog\n\n## [1.4.0] - 2026-03-03\n\n### Fixed\n\n- A retry stops\n", 7, "## [1.4.0] - 2026-03-03"),
    ("## [1.4.0](x)\n\n### Bug Fixes\n\n* one\n\n### [1.3.2](y)\n\n### Bug Fixes\n\n* two\n", 11, "### [1.3.2](y)"),
    ("History\n=======\n\n2.1 (2026-06-01)\n----------------\n\n* The last row is kept\n", 7, "2.1 (2026-06-01)"),
    ("Version 2.1\n===========\n\n* The last row is kept\n", 4, "Version 2.1"),
    ("## 1.4.0\n\n- one\n\n## [Unreleased]\n\n- two\n", 7, "## [Unreleased]"),
])
def test_the_version_of_a_changelog_line_is_found_in_its_heading(scratch, changelog, line, version):
    (scratch / "changelog.txt").write_text(changelog)
    assert run(heading(), scratch, {}, line=str(line))[0] == version + "\n"


def test_without_a_file_the_changelog_and_the_releases_go_through_a_pipe(scratch):
    [pipe] = re.findall(r"`(\| grep [^`]*)`", page())
    _name, fetch, _count, releases = commands("gh api")
    changelog = "## 1.4.0\n\n- A webhook retry stops (#41)\n- A new logo\n"
    answers = {"api repos/acme/shop/contents/CHANGELOG.md": changelog,
               "api repos/acme/shop/releases": "1.4.0 2026-03-03 | Fixes #41\n1.3.2 2026-02-01 | A new logo"}
    before = sorted(scratch.iterdir())
    for command, shown in ((fetch, "3:- A webhook retry stops (#41)\n"),
                           (releases, "1:1.4.0 2026-03-03 | Fixes #41\n")):
        asked, _, _file = command.rpartition(" > ")
        assert run(f"{asked} {pipe}", scratch, answers, name="CHANGELOG.md", word="webhook", number="41")[0] == shown
    assert sorted(scratch.iterdir()) == before
    assert "an error from `gh` in the output means that the place was not looked in" in flat()


def test_the_changelog_is_named_only_by_a_plain_file_name():
    [names] = [command for command in commands("gh api") if command.endswith("'") and "test(" in command]
    pattern = re.search(r'test\("([^"]+)"', names)[1]
    taken = [name for name in ("CHANGELOG.md", "changelog", "HISTORY.rst", "NEWS.txt", "CHANGELOG.$(id).md",
                               "changelog.d", "CHANGES.md;id", "README.md") if re.search(pattern, name, re.I)]
    assert taken == ["CHANGELOG.md", "changelog", "HISTORY.rst", "NEWS.txt"]


def picked(command: str, answer: object) -> list[str]:
    """What the command's own ``--jq`` program makes of GitHub's answer."""
    program = re.search(r"--jq '([^']*)'", command)[1]
    done = subprocess.run(["jq", "-r", program], input=json.dumps(answer), capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()


@needs_jq
def test_a_folder_is_not_taken_for_the_changelog():
    names = commands("gh api")[0]
    folder = [{"name": "README.md", "type": "file"}, {"name": "news", "type": "dir"},
              {"name": "changelog", "type": "dir"}]
    assert picked(names, folder) == []
    linked = [{"name": "CHANGES.md", "type": "symlink"}]
    assert picked(names, folder + linked + [{"name": "NEWS.rst", "type": "file"}]) == ["CHANGES.md", "NEWS.rst"]


@needs_jq
@pytest.mark.parametrize("drafts, count", [([], "0"), ([True], "0"), ([True, False, False], "2")])
def test_no_releases_reads_apart_from_releases_without_a_fitting_line(drafts, count):
    [counting] = [command for command in commands("gh api") if command.endswith("| length'")]
    assert "/releases?" in counting
    assert picked(counting, [{"tag_name": "1.4.0", "draft": draft} for draft in drafts]) == [count]
    assert "the third prints how many releases there are, and at 0 the rest of their look is left out" in flat()


def test_the_lines_above_are_read_when_the_heading_names_no_version():
    assert 'When that prints no version and no "Unreleased", read the lines above.' in flat()


def test_none_found_is_filed_only_after_a_look():
    template = (SKILLS / "file-github-issue" / "body-template.md").read_text(encoding="utf-8")
    assert "When the issues couldn't be looked in, leave the bullet out." in text_of("file-github-issue")
    [bullet] = [line for line in template.splitlines() if line.startswith("- **Issues:**")]
    assert "Leave the line out when the issues couldn't be looked in." in bullet


def test_a_full_look_says_that_there_may_be_more():
    assert "When nothing in it fits, say so" in flat()


def test_the_vault_gives_three_notes_at_most_while_filing_and_only_in_the_answer():
    assert "read at most 3 notes in all, and tell them only in the answer" in flat()


def test_the_rule_for_the_words():
    for said in ("two or three searches", "one to four words each", "with different words",
                 "never into a command's text", "Letters, digits, dots, hyphens and underscores only",
                 "no word that begins with a hyphen", "no `AND`, `OR` or `NOT`"):
        assert said in flat(), said


def test_words_stand_in_a_command_only_while_investigating_and_only_where_no_file_can_be_written():
    start = "Where no file can be written while investigating"
    [rule] = [part for part in flat().split(". ") if part.startswith(start)]
    for said in ("while investigating", "two to four plain words of your own", "letters, digits and hyphens only",
                 "each starting with a letter", "nothing copied"):
        assert said in rule, said
    assert "While filing it is always the file." in flat()


def test_the_sample_answers_keep_to_five_lines_and_say_what_was_searched():
    found, near, none = blocks("text")
    assert len(found.splitlines()) == 5 and len(near.splitlines()) <= 5 and len(none.splitlines()) == 1
    assert found.startswith("Seen before? It looks like it. Searched for ")
    assert near.startswith("Seen before? Near it. Searched for ")
    assert none.startswith("Seen before? Nothing like it in ") and "Searched for " in none and "Not looked in: " in none
    assert "at most 5 lines, the first and the last one included" in flat()


def test_it_looks_like_it_needs_a_line_that_fits_the_fault():
    assert "only when a line fits the fault itself" in flat()
    assert "holds only the words" in flat()


def test_fixed_in_comes_only_from_the_changelog_or_a_release():
    parts = [" ".join(part.split()) for part in re.split(r"\n\s*- ", page())]
    [rule] = [part for part in parts if part.startswith('**"Looks fixed in"')]
    for said in ("only where the changelog or a release names the issue or the fault", "the version the person has",
                 "what to compare", "updates nothing"):
        assert said in rule, said


def test_each_place_that_was_not_looked_in_has_its_words():
    for said in ("issues (switched off here)", "everything on GitHub (gh is not signed in)", "(no answer)",
                 "changelog (none in the top folder)", "releases (there are none)", "(this is a fork)",
                 "the vault (no Claudron here), (none set up) or (no answer)"):
        assert said in flat(), said
    assert "never as \"nothing found\"" in flat()
    assert "A place whose command fails, is declined or gives no answer within 20 seconds" in flat()
    assert "Seen before? Can't say. Not looked in: " in flat()


def test_an_open_issue_with_the_same_fault_speaks_against_a_fix_and_other_hits_are_left_out():
    assert ("When an open issue names the same fault, or may do so behind a title that is not shown, say that the fix "
            "may not hold.") in flat()
    assert "Leave out a hit whose title or line is about something else." in flat()


def test_the_notes_are_told_once():
    assert "neither they nor the notice that Claudron is missing stand in the answer again" in flat()


def test_a_match_ends_nothing_and_a_note_or_a_task_stays_out_of_public_places():
    [last] = re.findall(r"^5\. .*", page(), re.M | re.S)
    last = " ".join(last.split())
    assert "Only the person can say that an update or an existing issue is enough." in last
    assert "a note stands without its title and a team's task not at all, unless the person wants it there" in last


def test_the_contract_says_that_the_filing_skill_prints_no_notice():
    section = ENGINE.read_text(encoding="utf-8").partition("\n### 3.1 ")[2].partition("\n## ")[0]
    [line] = [line for line in section.splitlines() if "was seen before (`/claudna:file-github-issue`)" in line]
    assert "names the vault among the places it couldn't look in" in line
