"""What the shared reaper rules may do to an open question (#425), and what age and a gone branch may take."""
import re
from pathlib import Path

RULES = Path(__file__).resolve().parent.parent / "skills/_shared/reaper-rules.md"


def test_an_open_question_goes_only_when_answered_or_its_own_subject_is_closed():
    text = RULES.read_text(encoding="utf-8")
    rows = [[cell.strip() for cell in line.strip("|").split(" | ")] for line in text.splitlines()
            if line.startswith("| `Open Questions` |")]
    drops = [rule for _, rule, action in rows if "drop" in action and not action.startswith("never drop")]
    assert len(drops) == 2
    assert drops[0].startswith("The question is answered")
    assert drops[1].startswith("The question's own subject") and "In doubt, keep it" in drops[1]
    assert any("14d" in rule and action == "never drop by age" for _, rule, action in rows)


SESSION = RULES.parent.parent / "session"


def read(name: str) -> str:
    return " ".join((SESSION / name).read_text(encoding="utf-8").split())


def test_age_counts_from_the_handoff_that_is_read_and_only_on_resume():
    text = RULES.read_text(encoding="utf-8")
    aged = [line for line in text.splitlines()
            if re.match(r"\| `(Activity|Decisions)` \| Item timestamp", line)]
    assert len(aged) == 2
    assert all("before the date of the handoff that is read, on `resume` only |" in line for line in aged)
    assert "the `aged_from:` line of its header, else its `last_updated:`" in text


def test_a_finished_item_stays_at_resume_and_at_handoff_though_its_branch_is_gone():
    [row] = [line for line in RULES.read_text(encoding="utf-8").splitlines()
             if "PR/branch that no longer exists" in line]
    assert "does not say that its work is finished or merged" in row
    assert "the cap of 10 and the age at the next resume still apply to it" in row
    assert "on `resume`" not in row and row.endswith("| hard drop |")


def test_resume_dates_its_copy_and_only_a_checkpoint_keeps_the_line():
    assert "gets the time of this write as `last_updated:`, as every write does, and beside it `aged_from:`" \
        in read("resume.md")
    assert "A handoff leaves the line out; a checkpoint keeps it. A header without it is dated by `last_updated:`." \
        in read("templates.md")
    assert "Keep an `aged_from:` line in the header as it is." in read("checkpoint.md")
    assert "Leave out an `aged_from:` line" in read("handoff.md")
    assert "Leave out an `aged_from:` line" in read("handoff-auto.md")


def test_the_reads_a_resume_adds_are_granted_and_take_nothing_from_the_handoff():
    grants = (SESSION / "SKILL.md").read_text(encoding="utf-8")
    steps = (SESSION / "resume.md").read_text(encoding="utf-8").split("### 2. ")[1].split("### 3. ")[0]
    commands = re.findall(r"`((?:git log --|date -|gh pr list )[^`]*)`", steps)
    assert "git log --oneline -10 --all --source" in commands
    reads = [command for command in commands if command.startswith("gh pr list --state ")]
    assert [command.split()[4] for command in reads] == ["merged", "open"]
    assert all("<" not in command and "$" not in command and "--limit 100" in command for command in reads)
    for command in commands:
        if not command.startswith("gh "):
            assert f"'Bash({command})'" in grants
    assert "'Bash(gh pr list *)'" in grants
    assert "Neither command takes a value from the handoff" in " ".join(steps.split())


def test_only_reads_that_were_not_cut_say_that_nothing_was_merged_or_opened():
    assert "Nothing is kept from either read, and neither is cut: the one line" in read("resume.md")


def test_a_second_resume_of_a_session_reads_its_own_handoff():
    page = read("resume.md")
    assert "Unless another session was named, this session's own handoff comes first: ask with `--from-session <native-sid>` first" in page and "On `none`, ask again without it" in page


def test_the_legacy_import_names_the_session_workflow():
    assert "--decision initial|reimport --workflow session" in read("resume.md")


def test_a_pull_request_opened_since_is_counted_and_not_named():
    page = read("resume.md")
    assert "`gh pr list --state open --json number,createdAt --limit 100`" in page
    assert "Opened, still open: <count> This checkout may be older" in page
