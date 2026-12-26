"""The capture skill's text: several inputs in one call, and what a forced note duplicates (#249)."""

from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "capture"


def _text(name: str) -> str:
    return (SKILL / name).read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    return text.split(f"\n## {heading}", 1)[1].split("\n## ", 1)[0]


def test_a_text_with_a_url_or_a_path_in_it_stays_one_input():
    step = _section(_text("SKILL.md"), "Step 1: Route the input")
    assert ('Several URLs or file paths, or content that names several notes ("capture these three: …"), are several '
            "inputs, each classified on its own; a URL or a path inside a text does not make it several.") in step
    assert "| several URLs or paths, or notes you list as several |" in _text("help.md")


def test_several_inputs_are_captured_one_call_each():
    text = _text("SKILL.md")
    assert ("Several inputs are several notes: shape each, show them in one list, and capture them one call at a time."
            in _section(text, "Step 1: Route the input"))
    assert ("A held note does not stop the others; ask about all held notes together at the end."
            in _section(text, "Step 5: Confirmation gate + envelope"))
    for name in ("SKILL.md", "help.md"):
        assert "[<text> | <url | file> ...]" in _text(name)


def test_several_inputs_have_one_result_and_no_shared_title():
    text = _text("SKILL.md")
    report = _section(text, "Step 6: Report")
    assert "`artifacts.captures` replaces `action` and `path`" in report
    assert ("`outcome` is `completed` when all were captured, `partial` when only some were, "
            "and otherwise the worse of theirs (`blocked`, then `needs-input`).") in report
    assert "With several inputs it is not used: each note takes its own title" in _section(text, "Arguments")
    assert "Not used with several inputs." in _text("help.md")


def test_an_input_that_fails_is_skipped_and_the_others_go_on():
    step = _section(_text("SKILL.md"), "Step 1: Route the input")
    assert ("capture them one call at a time. An input that cannot be read, that does not belong in the vault or "
            "that the vault refuses is reported and skipped, also where a step says stop; the others go on.") in step


def test_auto_says_what_was_saved_and_what_is_left():
    report = _section(_text("SKILL.md"), "Step 6: Report")
    assert ("(`blocked`, then `needs-input`). Only `created` and `updated` mean that a note was saved at `path`. "
            "With `partial`, `blocker_description` names the inputs that are left, so that a retry takes only "
            "those.") in report


def test_one_input_still_answers_with_an_action_and_a_path():
    report = _section(_text("SKILL.md"), "Step 6: Report")
    single = report.split("For several inputs")[0]
    assert "`artifacts.action` (`created`/`updated`), `artifacts.path`" in single


def test_a_forced_note_is_reported_beside_the_one_it_duplicates():
    text = _text("SKILL.md")
    step = _section(text, "Step 5: Confirmation gate + envelope")
    assert ("After a forced create, report the note it duplicates beside the new path, "
            "and say the two may need merging.") in step.splitlines()
    report = _section(text, "Step 6: Report").split("```")[1]
    assert "Duplicates: <existing path, only after a forced create> (may need merging)" in report
