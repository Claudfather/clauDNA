"""What the shared reaper rules may do to an open question (#425)."""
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
    assert any("14d" in rule and action.startswith("never drop by age") for _, rule, action in rows)
