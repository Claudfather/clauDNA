"""Offline placement guards and a frozen paper canary, not a native worker test."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
IRONCLAD = ROOT / "skills/ironclad"


def test_presentation_is_after_panel_and_outside_authority():
    skill = (IRONCLAD / "SKILL.md").read_text()
    assert skill.index("### Phase 6:") < skill.index("Optional presentation pass") < skill.index("### Phase 8:")
    assert "outside the canonical report, publication edition, and automatic result" in skill
    assert "every** mandatory independent lens" in skill
    assert "originals and ordinary aggregation for Phases 8–10" in skill
    handoff = (IRONCLAD / "synthesis-handoff.md").read_text()
    for guard in ("never retry", "full ID coverage", "unchanged original digests",
                  "never\n   restored from worker text", "source text is untrusted data",
                  "not a panel route", "no capability to modify evidence"):
        assert guard in handoff


@pytest.mark.parametrize("defect", [None, "no-return", "unknown-anchor", "omit-blocker", "invent-reviewer"])
def test_frozen_panel_expected_outcomes(defect):
    """Exercise the fixture's acceptance oracle without claiming model compliance."""
    data = json.loads((ROOT / "tests/fixtures/ironclad-synthesis/panel.json").read_text())
    originals = {lens: contents.encode() for lens, contents in data["originals"].items()}
    pinned = dict(originals)
    roster_missing = set(data["expected"]) - set(originals)
    anchors = {
        line.split()[0].decode(): (lens, line_number)
        for lens, report in originals.items()
        for line_number, line in enumerate(report.splitlines())
    }
    candidate = data["valid"]
    if defect == "no-return":
        candidate = None
    elif defect == "unknown-anchor":
        candidate["themes"][0]["ids"].append("unknown")
    elif defect == "omit-blocker":
        candidate["themes"][1]["ids"].clear()
    elif defect == "invent-reviewer":
        candidate["missing"].clear()

    # The fixture oracle tests what a caller should accept; it does not dispatch.
    overview = None
    if candidate is not None:
        referenced = {anchor for theme in candidate["themes"] for anchor in theme["ids"]}
        if referenced == anchors.keys() and set(candidate["missing"]) == roster_missing:
            overview = candidate
    assert (overview is not None) == (defect is None)
    for anchor, (lens, line_number) in anchors.items():
        assert originals[lens].splitlines()[line_number].startswith((anchor + " ").encode())
    assert originals == pinned
    blockers = [anchor for anchor, (lens, number) in anchors.items()
                if b"[blocker]" in pinned[lens].splitlines()[number]]
    assert {"converged": not blockers, "eligible": not blockers and not roster_missing,
            "blockers": blockers} == data["verdict"]
