"""`build` sets the plan beside the change before it says it is done."""

from __future__ import annotations

from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "build" / "SKILL.md"


def step(heading: str) -> str:
    text = SKILL.read_text(encoding="utf-8")
    assert text.count(f"\n### {heading}\n") == 1, heading
    rest = text.split(f"\n### {heading}\n", 1)[1]
    return " ".join(rest.split("\n### ", 1)[0].split("\n## ", 1)[0].split())


def test_the_table_has_a_fixed_shape():
    audit = step("Step 6: Verify")
    assert "`| Plan step | In the change | Evidence |`" in audit
    for outcome in ("`as planned`", "`done another way: what, and why`", "`not done: why`"):
        assert outcome in audit
    assert "Done another way is an answer, not a fault." in audit
    assert "one row for each step or criterion assigned to this build" in audit


def test_what_no_step_names_is_read_from_the_change():
    audit = step("Step 6: Verify")
    assert "`Changed, named by no step:`" in audit
    assert "`git diff --stat <base>...HEAD`" in audit
    assert "Read the files from that command, never from memory." in audit
    assert "A file name stands on its own line and goes into no command." in audit
    assert "Past 20 files, list the first 20 and then `and N more`." in audit


def test_the_table_reaches_the_pull_request():
    assert "the plan-and-change table from Step 6" in step("Step 7: Open the PR")


def test_a_public_pull_request_quotes_only_a_plan_that_is_in_the_repository():
    pr = step("Step 7: Open the PR")
    assert (
        "In a public PR, or when you can't tell, the plan-and-change table quotes a plan step only "
        "if the plan is an issue of that repository or a file committed in it." in pr
    )
    assert "Otherwise it names the steps by number, with no text or quotation from the plan in any column" in pr
    assert "says where the person finds the full table" in pr
    assert "On screen and in the `--auto` result the table stays full." in pr


def test_the_table_reaches_the_result():
    result = step("Step 9: Result")
    assert "the plan-and-change table" in result.split("In unattended mode", 1)[0]
    assert "`plan_vs_change` (step, outcome, why, evidence) and `unplanned` (a list)" in result
