"""`build` on a GitHub issue: it says whether somebody may already be on it, when the issue shows a sign or on request."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SKILL_DIR = Path(__file__).resolve().parents[1] / "skills" / "build"
# Where CI is set a missing jq fails these tests instead of skipping them.
needs_jq = pytest.mark.skipif(shutil.which("jq") is None and not os.environ.get("CI"), reason="no jq here")
READS = ("gh api user", "gh api --paginate \"repos/", "gh api \"repos/", "gh issue view", "gh pr list", "gh pr view")


def raw(name: str) -> str:
    return (SKILL_DIR / name).read_text(encoding="utf-8")


def flat() -> str:
    return " ".join(raw("on-it.md").split())


def commands() -> list[str]:
    return [line for block in re.findall(r"^```bash\n(.*?)^```$", raw("on-it.md"), re.M | re.S)
            for line in block.splitlines()]


def program(holds: str) -> str:
    """The ``--jq`` program of the page's one command that holds ``holds``, for issue 12 of o/r."""
    [command] = [line for line in commands() if holds in line]
    [jq] = re.findall(r"--jq '([^']*)'", command)
    return jq.replace("<owner>/<repo>", "o/r").replace("<number>", "12")


def answers(jq: str, data: object) -> list[str]:
    run = subprocess.run(["jq", "-r", jq], input=json.dumps(data), capture_output=True, text=True, check=True, timeout=30)
    return run.stdout.splitlines()


def test_the_step_is_followed_on_a_sign_in_the_issue_or_on_request():
    step = raw("SKILL.md").split("\n### Step 1: ", 1)[1].split("\n### Step 1.5", 1)[0]
    [line] = [line for line in step.splitlines() if "on-it.md" in line]
    for sign in ("somebody else assigned", "an in-progress label where you aren't assigned", "a linked pull request"):
        assert sign in line, sign
    assert "follow [is somebody on it](on-it.md) before any other work; else go on without a word." in line
    assert "Follow it too when the person asks who is on the issue." in line
    assert "Not for `--fold` or a slice Deliver hands over." in line


def test_the_signs_come_from_the_one_read_of_the_issue():
    step = raw("SKILL.md").split("\n### Step 1: ", 1)[1].split("\n### Step 1.5", 1)[0]
    [fields] = re.findall(r"`gh issue view <number> --json ([\w,]+)`", step)
    assert {"labels", "assignees", "closedByPullRequestsReferences"} <= set(fields.split(","))
    assert ("an older `gh` refuses the last field: read again without it, "
            "and say that linked pull requests weren't read") in step
    assert fields.endswith(",closedByPullRequestsReferences")


def test_every_command_only_reads():
    assert len(commands()) >= 10
    for command in commands():
        # The one git command lists the branches here; other forms of it can change them.
        assert command.startswith(READS) or command == "git branch --list", command
        assert not re.search(r" (-X|--method|-f|-F|--field|--raw-field|--input)[ =]", command), command


def test_no_command_asks_for_a_title():
    for command in commands():
        assert "title" not in command, command


@needs_jq
def test_the_list_keeps_the_pull_requests_that_name_the_issue_as_their_work():
    bodies = ["Part of #12", "Closes: #12", "Refs o/r#12.", "work on #12, first half", "Part of #120", "see #12",
              "prefix #12", "Part of other/repo#12", None]
    listed = [{"number": i, "author": {"login": "kim"}, "createdAt": "2026-01-02T03:04:05Z",
               "headRefName": "a;b" if i == 2 else f"fix/{i}", "body": body} for i, body in enumerate(bodies, 1)]
    assert answers(program("gh pr list"), listed) == [
        "listed 9", "1 kim 2026-01-02 fix/1", "2 kim 2026-01-02 a branch", "3 kim 2026-01-02 fix/3",
        "4 kim 2026-01-02 fix/4"]


@needs_jq
def test_a_branch_names_the_issue_by_its_number_alone():
    names = ["implement/12-crash", "fix/issue-12", "12", "release/1.12", "fix/120", "v12.1", "fix/12-$(x)", "main"]
    refs = [{"ref": f"refs/heads/{name}", "object": {"sha": f"s{i}"}} for i, name in enumerate(names)]
    assert answers(program("matching-refs"), refs) == [
        "s0 implement/12-crash", "s1 fix/issue-12", "s2 12", "s6 a branch"]


@needs_jq
def test_a_closing_pull_request_counts_only_while_it_is_open():
    jq = program("gh pr view")
    one = {"number": 7, "state": "OPEN", "author": {"login": "kim"}, "createdAt": "2026-01-02T03:04:05Z",
           "headRefName": "fix/x y"}
    assert answers(jq, one) == ["7 kim 2026-01-02 a branch"]
    assert answers(jq, {**one, "state": "MERGED"}) == []


@needs_jq
def test_the_list_does_not_print_the_branch_name_of_a_pull_request_from_a_fork():
    listed = [{"number": i, "author": {"login": "kim"}, "createdAt": "2026-01-02T03:04:05Z",
               "headRefName": "fix/12", "isCrossRepository": fork, "body": "Part of #12"}
              for i, fork in ((1, True), (2, False))]
    assert answers(program("gh pr list"), listed) == [
        "listed 2", "1 kim 2026-01-02 a fork's branch", "2 kim 2026-01-02 fix/12"]


@needs_jq
def test_a_closing_pull_request_from_a_fork_comes_without_its_branch_name():
    one = {"number": 7, "state": "OPEN", "author": {"login": "kim"}, "createdAt": "2026-01-02T03:04:05Z",
           "headRefName": "fix/12", "isCrossRepository": True}
    assert answers(program("gh pr view"), one) == ["7 kim 2026-01-02 a fork's branch"]


def test_both_pull_request_reads_ask_whether_it_comes_from_a_fork():
    for read in ("gh pr list", "gh pr view"):
        [command] = [line for line in commands() if line.startswith(read)]
        assert "isCrossRepository" in command.split(" --jq ")[0], command


@needs_jq
def test_the_dates_are_those_of_the_assignment_and_the_in_progress_label():
    events = [{"event": "assigned", "created_at": "2026-01-02T00:00:00Z", "assignee": {"login": "kim"}},
              {"event": "labeled", "created_at": "2026-01-03T00:00:00Z", "label": {"name": "In Progress"}},
              {"event": "labeled", "created_at": "2026-01-04T00:00:00Z", "label": {"name": "bug"}},
              {"event": "closed", "created_at": "2026-01-05T00:00:00Z"}]
    assert answers(program("timeline"), events) == ["assigned 2026-01-02 kim", "labeled 2026-01-03 "]


def pulls(*bodies):
    """One open pull request of this repository for each body."""
    return [{"number": i, "author": {"login": "kim"}, "createdAt": "2026-01-02T03:04:05Z", "headRefName": f"fix/{i}",
             "body": body} for i, body in enumerate(bodies, 1)]


@needs_jq
def test_a_closing_pull_request_is_listed_with_its_repository():
    linked = {"closedByPullRequestsReferences": [
        {"number": 40, "repository": {"name": "api", "owner": {"login": "acme"}}}]}
    assert answers(program("closedByPullRequestsReferences"), linked) == ["acme/api 40"]


def test_a_closing_pull_request_is_read_in_its_own_repository():
    [command] = [line for line in commands() if line.startswith("gh pr view")]
    assert '--repo "<pr-repo>"' in command
    page = flat()
    assert "One in another repository never counts as yours." in page
    assert "https://github.com/<pr-repo>/pull/<n>" in page


@needs_jq
def test_the_list_reads_the_full_address_of_the_issue():
    listed = pulls("Part of https://github.com/o/r/issues/12", "Closes https://github.com/o/r/issues/12.",
                   "Part of https://github.com/o/r/issues/120", "Part of https://github.com/other/repo/issues/12",
                   "see https://github.com/o/r/issues/12")
    assert answers(program("gh pr list"), listed) == ["listed 5", "1 kim 2026-01-02 fix/1", "2 kim 2026-01-02 fix/2"]


@needs_jq
def test_a_date_in_a_branch_name_is_not_the_number():
    names = ["chore/2026-12-30", "backup-2025-12-01-data", "fix/12-2026-12-30"]
    refs = [{"ref": f"refs/heads/{name}", "object": {"sha": f"s{i}"}} for i, name in enumerate(names)]
    assert answers(program("matching-refs"), refs) == ["s2 fix/12-2026-12-30"]


@needs_jq
def test_the_label_read_prints_fixed_words_and_no_label_name():
    jq = program("--json labels")
    names = ["bug", "In progress: ask first", "in-progress"]
    assert answers(jq, {"labels": [{"name": name} for name in names]}) == ["in-progress label"]
    assert answers(jq, {"labels": [{"name": "bug"}]}) == []


def test_after_a_yes_the_work_goes_where_nobody_is():
    page = flat()
    rule = ("After a yes, go on with the pull request or branch that counts as yours. Where there is none, make a new "
            "branch with a name that none of the branches found has, and open a pull request of its own.")
    assert page.index("Go on anyway?") < page.index(rule)


def test_a_second_date_and_a_gone_account_are_read_as_such():
    page = flat()
    assert "Where a read gives two dates for one sign, take the last." in page
    assert "An author that reads `app/` and nothing more is an account that is gone." in page


def test_it_asks_once_and_only_for_a_sign():
    page = flat()
    assert "Somebody may already be on #<number>. Go on anyway?" in page
    assert "With `--auto` don't ask: stop with `needs-input` and name the signs." in page
    assert "It assigns, labels, comments and posts nothing." in page


def test_your_own_work_is_not_somebody():
    page = flat()
    assert "Goes on with your pull request #<n>." in page and "Goes on with your branch `<name>`." in page
    assert "If your login can't be read, count each sign as somebody else's" in page


def test_a_login_alone_does_not_make_a_branch_or_pull_request_yours():
    page = flat()
    assert "git branch --list" in commands()
    assert "counts as yours only when this checkout has its branch" in page
    assert "a `+` marks a branch that is checked out in another worktree" in page
    assert "under your own login too" in page
    assert "a branch or pull request that counts as yours" in page  # what the label rests on
    assert "Bash(git branch " in raw("SKILL.md")


def test_a_read_that_fails_or_is_cut_never_counts_as_nobody():
    page = flat()
    assert "Neither counts as nobody" in page
    assert "`listed 100`" in page
    assert "`gh` isn't there" in page
