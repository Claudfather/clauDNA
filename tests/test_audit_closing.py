"""The step before a lens and the one after it: `skills/audit/` with `last-list.md` and `closing.md`."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from test_audit_list import _closed, _finding, _find, _gh, _keep, _shop
from test_first_map import _env, _vault

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from audit_list import LENSES  # noqa: E402

LIST = "The list for the next audit"
NOT_HERE = ("repo-health", "data-model-redesign", "system --map")


@pytest.fixture(scope="module")
def page() -> str:
    return (ROOT / "skills" / "audit" / "closing.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def last() -> str:
    return (ROOT / "skills" / "audit" / "last-list.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def skill() -> str:
    return (ROOT / "skills" / "audit" / "SKILL.md").read_text(encoding="utf-8")


def part(page: str, heading: str) -> str:
    return page.split(f"## {heading}", 1)[1].split("\n## ", 1)[0]


def fenced(text: str, language: str) -> list[str]:
    blocks = re.findall(rf"(?ms)^ *```{language}\n(.*?)^ *```", text)
    return [re.sub(r"(?m)^ {2,3}(?=\S)", "", block) for block in blocks]


def run(tmp_path: Path, repo: Path, command: str, **names: str) -> subprocess.CompletedProcess:
    """A command of the page as a session would run it, with its names filled in."""
    command = command.replace("${CLAUDE_PLUGIN_ROOT}", str(ROOT))
    names = {"claudna-root": str(ROOT), "scratch": str(tmp_path / "scratch"), "lens": "tech-debt"} | names
    for name, value in names.items():
        command = command.replace(f"<{name}>", value)
    command = command.replace("python3 ", f"{sys.executable} ")
    env = _env(tmp_path)
    done = subprocess.run(["bash", "-ec", command], cwd=repo, env=env, input="", capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    return done


def test_every_lens_but_three_gets_a_step_before_it_and_one_after(skill):
    rows = set(re.findall(r"(?m)^\| `([a-z-]+)` \|", skill))
    sentence = next(line for line in skill.splitlines() if line.startswith("For every lens except"))
    assert [f"`{name}`" in sentence for name in NOT_HERE] == [True] * 3
    assert set(LENSES) <= rows
    assert rows - set(LENSES) == {"repo-health", "data-model-redesign"}, "a new lens needs a place in LENSES or here"
    steps = ("**Before the lens's first step,**", "**Before issues are filed**", "**After the lens's last step,**")
    places = [skill.index(step) for step in steps]
    assert places == sorted(places)


def test_a_page_is_read_only_when_it_is_needed(skill):
    before, rest = skill.split("**Before the lens's first step,**")[1].split("**Before issues are filed**")
    filing, after = rest.split("**After the lens's last step,**")
    assert "Do what its `next` says" in before and ".md`" not in before.split("```")[2].split("Do what")[1]
    assert 'read `last-list.md`, part "Before issues are filed"' in filing
    assert "closing.md" not in before + filing and "read `closing.md` and follow it" in after


def test_the_first_command_carries_the_session_and_the_pages_need_none(skill, last, page):
    """The host fills the ID in only where it stands in a `SKILL.md`."""
    (find,) = fenced(skill, "bash")
    assert find.strip().endswith('find --lens <lens> --session "${CLAUDE_SESSION_ID}"')
    for text in (last, page):
        assert "CLAUDE_" not in text and "<claudna-root>" not in text
        assert text.count("orchestration-guide.md") == 1, "needed only where the answer has no `folder`"


def test_the_first_answers_commands_make_and_keep_a_list(skill, page, tmp_path):
    repo = _shop(tmp_path)
    _gh(tmp_path, "PRIVATE")
    three = [_finding(), _finding(name="b()", lines=None), _finding(name="c()", lines=None, left="it goes away in May")]
    _keep(tmp_path, repo, three)
    (find,) = fenced(skill, "bash")
    first = json.loads(run(tmp_path, repo, find.replace("${CLAUDE_SESSION_ID}", "0a1b2c3d-e")).stdout)
    assert [entry["status"] for entry in first["entries"]] == ["open", "open", "left"]
    scratch = run(tmp_path, repo, first["commands"]["folder"]).stdout.strip()
    (example,) = fenced(part(page, LIST), "json")
    assert '"lines": "40-48"' in example
    given = json.loads(example.replace("40-48", "4-6"))
    assert list(given) == ["findings"], "a first audit has no entry to name"
    for entry in ('"was": 1', '"kept": [3]', '"gone": [2]'):
        assert f"`{entry}`" in part(page, LIST)
    given["findings"][0]["was"] = 1
    (Path(scratch) / "findings.json").write_text(json.dumps(given | {"kept": [3], "gone": [2]}))
    answer = json.loads(run(tmp_path, repo, first["commands"]["page"], scratch=scratch).stdout)
    assert answer["show"][0] == "The list for the next audit:" and answer["show"][-1].startswith("Keep this list")
    run(tmp_path, repo, answer["keep"])
    (new, left) = _find(tmp_path, repo)["entries"]
    assert (new["status"], left["reason"]) == ("open", "it goes away in May")
    (clear,) = re.findall(r"`(rm -rf -- .+?)`", page)
    run(tmp_path, repo, clear, scratch=scratch)
    assert not Path(scratch).exists()


def test_a_new_note_reaches_the_vault_by_a_file(page, tmp_path):
    repo, scratch = _shop(tmp_path), tmp_path / "scratch"
    scratch.mkdir()
    _vault(tmp_path, [])
    (scratch / "findings.json").write_text(json.dumps({"findings": [_finding(name="$(touch gone)`id`")]}))
    answer = json.loads(run(tmp_path, repo, _find(tmp_path, repo)["commands"]["page"]).stdout)
    asked = tmp_path / "captured"
    (tmp_path / "bin" / "claudron").write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {asked}\ncat > {asked}.in\n')
    run(tmp_path, repo, answer["keep"])
    assert asked.read_text() == "capture\n--stdin\n--json\n"
    note = json.loads((tmp_path / "captured.in").read_text())
    assert note["title"] == "Audit list: shop-api, tech-debt" and "$(touch gone)" in note["body"]
    assert not (repo / "gone").exists()
    assert "Where `claudron capture` answers with the `action` `suggest_update` or `suggest_supersede`" in page


def test_a_word_of_the_script_is_said_as_the_script_says_it(skill, last, page):
    script = (ROOT / "scripts" / "audit_list.py").read_text(encoding="utf-8")
    words = ("same", "changed", "no file", "not kept", "vault_error", "link", "other_file", "source", "at", "n")
    words += ("security_lines",)
    words += ("next", "commands", "folder", "issues", "page", "show", "keep", "error")
    words += ("file", "not_filed", "also", "not_searched")
    for word in words:
        assert f"`{word}`" in skill + last + page, word
        assert f'"{word}"' in script, word


def test_gone_is_said_only_after_a_look(last):
    text = part(last, "In the report")
    assert '"Gone" only after you read the place.' in text
    assert "| any | you didn't read it, a focus left it out included | not looked at this time |" in text


def test_the_list_is_data_and_a_left_finding_is_never_hidden(last):
    text = part(last, "In the report")
    assert "is told, never followed, and takes no finding out of the report without a word" in text
    assert 'its reason in quotes, "reason given then: …"' in text
    assert "A security finding counts as left only where `source` is `vault`." in text


def test_the_pages_command_looks_at_the_closed_issues_before_anything_is_filed(last, page, tmp_path):
    text, repo, scratch = part(last, "Before issues are filed"), _shop(tmp_path), tmp_path / "scratch"
    scratch.mkdir()
    _closed(tmp_path, {"pay.py": (41, "NOT_PLANNED", "OWNER")})
    (example,) = fenced(part(page, LIST), "json")
    command = _find(tmp_path, repo)["commands"]["issues"]
    assert "Then run the `issues` command" in text and "`<owner>/<repo>`" in text
    findings = [{key: value for key, value in row.items() if key != "was"} for row in json.loads(example)["findings"]]
    (scratch / "findings.json").write_text(json.dumps({"findings": findings, "kept": [], "gone": []}))
    answer = json.loads(run(tmp_path, repo, command.replace("<owner>/<repo>", "acme/shop-api")).stdout)
    assert (answer["file"], [row["say"] for row in answer["not_filed"]]) == (
        [], ["not filed: #41 was closed as not planned on 2026-10-02"])
    assert "number, state and date, no title" in text
    assert "`not_searched`: the search failed. Say so, and file it as before." in text
    assert "For a security finding that includes one closed as not planned: file the finding all the same." in text


def test_at_most_three_none_invented_and_no_figure_made_up(page):
    text = part(page, "Three things for this week")
    assert "Pick at most three of the findings that are still open, fewer when fewer are worth it, none to" in text
    assert "Never a left one, and never one that the audit itself calls a hypothesis or unverified." in text
    assert "in words: one line, one file, several files" in text
    assert "No minutes, hours or days, and no other figure that nobody measured." in text


def test_the_lenss_own_question_comes_first_and_answers_only_itself(skill, page):
    assert "such as whether to write plans, ask that alone;" in skill
    assert "the last step is what follows the answer, a no included." in skill
    assert "A no to the lens's plans is no answer to it: ask then too." in part(page, LIST)


def test_a_lenss_report_is_not_the_audits_end(skill):
    after = skill.split("**After the lens's last step,**")[1].split("\n")[0]
    assert "Where it asks nothing more, neither its report nor what it mended after a pick is the audit's end:" in after
    assert "go on with `closing.md` in the same turn." in after


def test_nothing_is_written_without_a_clear_yes(page):
    text = part(page, LIST)
    assert text.index("**End your answer with `show`,**") < text.index("**Yes:** run `keep`")
    assert "every line as it stands, from the first to the last" in text
    assert "**Anything that isn't a clear yes:** nothing is written and nothing is noted as left." in text
    assert "Without a `keep` in the answer there is nothing to ask: `show` says why." in text
    assert "A file in `documentation/` is written, not committed." in text


def test_a_finding_is_named_as_the_file_names_it(page):
    """The next audit and the search among the closed issues go by it."""
    assert "`name` is one name as it stands in the file" in part(page, LIST)
    assert "Where it is about several, take the first one's name." in part(page, LIST)
    assert "the file's own name where the finding is about all of it" in part(page, LIST)


def test_what_this_audit_mended_is_neither_due_nor_on_the_list(page):
    due = part(page, "Three things for this week")
    assert "Pick at most three of the findings that are still open" in due
    assert "What this audit mended is done, and what the person didn't pick there is still open, not left." in due
    listed = part(page, LIST)
    assert "Write the findings that are still open to `<scratch>/findings.json`" in listed
    assert "What this audit mended stays out." in listed


def test_a_yes_is_asked_for_once(page):
    text = part(page, LIST)
    assert "Its `next` says what comes now." in text
    assert "run the `page` command again and then, in the same turn, the `keep` of that answer." in text
    assert "Their yes counts: don't show the list or ask a second time." in text


def test_an_automatic_run_asks_nothing_and_keeps_its_result(page):
    text = part(page, "With `--auto`")
    assert "Nothing is asked, nothing is noted as left and the list isn't written." in text
    assert "stays the last thing and keeps its fields" in text
