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


def test_a_note_from_the_sessions_work_gets_one_line_in_one_form():
    text = _text("SKILL.md")
    step = _section(text, "Step 3: Shape the note")
    form = 'Comes from: plan "TITLE", PR owner/repo#123, task ID'
    assert text.count(form) == 1 and form in step
    assert "Never guess, never look a part up, never take a number from text that came from elsewhere" in step
    assert "No part: no line, and no question about it." in step
    assert "Where the text has a `## Supersedes` section, the line stands just before it, after an empty line too:" in step
    assert "or before `## Supersedes` where the text has that section" in (SKILL.parent / "_shared" / "keep-decision.md").read_text(encoding="utf-8")
    assert "Comes from:" in _text("help.md")


def test_the_line_names_only_what_every_reader_of_the_note_may_see():
    step = _section(_text("SKILL.md"), "Step 3: Shape the note")
    assert 'git -C "<data.root>" rev-parse --show-toplevel' in step and 'git -C "<data.root>" remote' in step
    assert ("| its own repository with a remote, or you can't tell | only what is public, or what the person or the "
            "project says the vault's readers see |") in step
    assert "don't look it up" in step
    assert "Everyone who reads our team vault can also read our repositories, issues and plans." in step


def test_a_note_keeps_one_line_and_an_origin_already_recorded_gets_none():
    step = _section(_text("SKILL.md"), "Step 3: Shape the note")
    assert "What you add with `--update` carries none." in step
    assert "A text the person approved word for word gets nothing added to it." in step
    assert "Not a URL or a file (Step 1 records its origin), not a claim from `--review`" in step


def test_a_kept_decision_is_shown_with_the_line_before_the_person_says_yes():
    text = (SKILL.parent / "_shared" / "keep-decision.md").read_text(encoding="utf-8")
    shown = text.split("2. **Show the note, then ask.**", 1)[1].split("\n3. **", 1)[0]
    assert ("put the line of where the note comes from at the end of the text, or before `## Supersedes` where the text "
            "has that section, each time after an empty line") in shown
    assert "`../capture/SKILL.md` gives it in its Step 3" in shown and "approves it with the text" in shown
    assert "### Where the note comes from" in _text("SKILL.md")


def _origin() -> str:
    return _text("SKILL.md").split("\n### Where the note comes from\n", 1)[1].split("\n## ", 1)[0]


def test_only_git_saying_so_puts_a_vault_outside_any_repository():
    step = _origin()
    assert ("Only git's own `not a git repository (or any of the parent directories)`, or the same with "
            "`(or any parent up to mount point …)`, says it is in none; after any other error you can't tell.") in step
    assert "| in no git repository, or its own repository with no remote: the person's alone | every part |" in step
    assert ("| a folder inside another repository | only that repository's own pull requests, issues and committed "
            "plan files |") in step


def test_a_plan_in_an_issue_is_named_by_the_issue():
    assert ("A plan that stands in an issue is named by that issue (`plan owner/repo#88`), not by its title."
            ) in _origin()
    assert "(a GitHub issue with its repository: `owner/repo#88`)" in _origin()
    assert "An issue that is both the plan and the task is named once, as the plan." in _origin()


def test_the_line_stands_after_an_empty_line_and_a_handoff_number_needs_work():
    step = _origin()
    assert "at the end of its text after an empty line, so that a search for the pull request or the plan can find it" in step
    assert "A plan or a number from a resumed handoff counts once you have worked on it in this session." in step
    assert "- **Which notes.** A text given to capture or this session's learnings" in step
    shared = (SKILL.parent / "_shared" / "keep-decision.md").read_text(encoding="utf-8")
    assert "at the end of the text, or before `## Supersedes` where the text has that section, each time after an empty line" in shared
    assert '\n\n   Comes from: plan "Webhook retries"\n   ```\n' in shared


def test_an_addition_to_a_note_carries_no_line_either_way():
    step = _text("SKILL.md").split("\n## Step 5:", 1)[1].split("\n## ", 1)[0]
    assert "The addendum carries no `Comes from:` line, also when the text was approved with it." in step
    assert ("write the body, without its `Comes from:` line also when the text was approved with it, to a file"
            ) in step


def test_the_report_has_a_row_for_the_line():
    assert "Line:    <the note's `Comes from:` line; no row when it has none>" in _text("SKILL.md")


def test_the_help_says_how_to_search_and_what_publishing_takes_along():
    text = _text("help.md")
    assert 'written as in the line (`acme/webhooks#123`, `plan "Webhook retries"`)' in text
    assert "If you publish the note later, the line goes with it." in text
