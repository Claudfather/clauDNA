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


def test_the_table_reaches_the_result():
    result = step("Step 9: Result")
    assert "the plan-and-change table" in result.split("In unattended mode", 1)[0]
    assert "`plan_vs_change` (step, outcome, why, evidence) and `unplanned` (a list)" in result
