"""The capture skill's text: several inputs in one call, and what a forced note duplicates (#249)."""

from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "capture"


def _text(name: str) -> str:
    return (SKILL / name).read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    return text.split(f"\n## {heading}", 1)[1].split("\n## ", 1)[0]


def test_several_inputs_are_captured_one_call_each():
    text = _text("SKILL.md")
    assert ("Several inputs are several notes: shape each, show them in one list, and capture them one call at a time."
            in _section(text, "Step 1: Route the input"))
    assert ("A held note does not stop the others; ask about all held notes together at the end."
            in _section(text, "Step 5: Confirmation gate + envelope"))
    for name in ("SKILL.md", "help.md"):
        assert "[<text | url | file> ...]" in _text(name)


def test_a_note_created_anyway_is_reported_beside_the_one_it_duplicates():
    text = _text("SKILL.md")
    create = next(line for line in _section(text, "Step 5: Confirmation gate + envelope").splitlines()
                  if line.lstrip().startswith("- *create*"))
    assert create.endswith("After creating anyway, report the note it duplicates beside the new path, "
                           "and say the two may need merging.")
    report = _section(text, "Step 6: Report").split("```")[1]
    assert 'Duplicates: <existing path, only after "create anyway"> (may need merging)' in report
