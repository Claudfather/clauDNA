"""`build` sets the plan beside the change before it says it is done."""

from __future__ import annotations

from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "build" / "SKILL.md"


def step(heading: str) -> str:
    text = SKILL.read_text(encoding="utf-8")
    assert text.count(f"\n### {heading}\n") == 1, heading
    rest = text.split(f"\n### {heading}\n", 1)[1]
    return " ".join(rest.split("\n### ", 1)[0].split("\n## ", 1)[0].split())


def flat(name: str) -> str:
    return " ".join(SKILL.with_name(name).read_text(encoding="utf-8").split())


def test_the_table_has_a_fixed_shape():
    audit = step("Step 6: Verify")
    assert "`| Plan step | In the change | Evidence |`" in audit
    for outcome in ("`as planned`", "`done another way: what, and why`", "`not done: why`"):
        assert outcome in audit
    assert "Done another way is an answer, not a fault." in audit
    assert "one row for each step or criterion assigned to this build" in audit


def test_the_table_is_presented_to_the_person():
    assert "set the plan beside the change and present it to the person, one row" in step("Step 6: Verify")


def test_what_no_step_names_is_read_from_the_change():
    audit = step("Step 6: Verify")
    assert "`Changed, named by no step:`" in audit
    assert "`git diff --name-status <base>...HEAD`" in audit
    assert "--stat" not in audit
    assert "Read the files from that command, never from memory." in audit
    assert "A file name stands on its own line and goes into no command." in audit
    assert "Past 20 files, list the first 20 and then `and N more`." in audit


def test_the_table_reaches_the_pull_request():
    assert "the plan-and-change table from Step 6" in step("Step 7: Open the PR")


def test_a_plan_outside_the_repository_lends_nothing_to_what_is_public():
    work = step("Step 5: Branch and implement")
    rule = (
        "Unless the repository is known to be private, a plan that is neither an issue of that repository "
        "nor a file committed in it gives no text, name or reference to the branch name, a commit message, "
        "or the PR's title or description: word those from what the change does."
    )
    assert rule in work
    assert work.index(rule) < work.index("create `implement/<slug>`")
    assert SKILL.read_text(encoding="utf-8").count("known to be private") == 1


def test_the_table_in_such_a_pull_request_names_steps_by_number():
    pr = step("Step 7: Open the PR")
    assert "Where Step 5 keeps a plan's text out, the plan-and-change table in the PR names the steps by number" in pr
    assert ("with no text, name or quotation from the plan in any column, so a reason names only what the change "
            "holds, and says in words, without a path or file name, where the person finds the full table.") in pr
    assert "On screen and in the `--auto` result the table stays full." in pr


def test_the_plan_keeps_its_own_words():
    audit = step("Step 6: Verify")
    assert ("Once the challenge round is over, never reword a step of the plan; ticking it or setting status is "
            "not rewording.") in audit


def test_the_table_reaches_the_result():
    result = step("Step 9: Result")
    assert "the plan-and-change table" in result.split("In unattended mode", 1)[0]
    assert "`plan_vs_change` (step, outcome, why, evidence) and `unplanned` (a list)" in result


def test_a_bug_report_gets_no_table():
    assert ("(not for a bug report: it has no steps and gets neither this table nor the list under it)"
            in step("Step 6: Verify"))
    assert ("A report has no steps, so it gets no plan-and-change table: none in a message, none in the "
            "description, and no `plan_vs_change` or `unplanned` in the result.") in flat("bug-report.md")


def test_the_table_in_the_pull_request_is_of_the_tested_commit():
    assert ("Bring the table and the list under it up to date with the tested commit before they go in."
            in step("Step 7: Open the PR"))


def test_only_an_issue_of_this_repository_is_closed_or_named_as_parent():
    pr = step("Step 7: Open the PR")
    assert "reference the parent, only where it is an issue of this repository, without closing keywords." in pr
    assert "use the issue's normal closing reference, only for an issue of this repository," in pr


def test_only_a_committed_plan_is_archived():
    assert ("Only a plan file committed in this repository is archived; any other stays where it is and is never "
            "added to a commit.") in step("Step 7: Open the PR")
