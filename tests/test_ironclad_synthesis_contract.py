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
    for guard in ("no retry", "full ID coverage", "unchanged original digests",
                  "never\n   restored from worker text", "source text is untrusted data",
                  "not a panel route", "no capability to modify evidence"):
        assert guard in handoff


@pytest.mark.parametrize("packet", ["panel", "polish-round"])
@pytest.mark.parametrize("defect", [None, "no-return", "unknown-anchor", "omit-blocker", "roster-mismatch"])
def test_frozen_panel_expected_outcomes(packet, defect):
    """Exercise the fixture's acceptance oracle without claiming model compliance."""
    data = json.loads((ROOT / f"tests/fixtures/ironclad-synthesis/{packet}.json").read_text())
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
    elif defect == "roster-mismatch":
        candidate["missing"].append("not-on-roster")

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


def test_review_work_finalizes_once_and_polish_owns_followup():
    review = (ROOT / "skills/review-work/SKILL.md").read_text()
    bundle = review.split("### Finalize a private round for Polish", 1)[1].split("## Shared support files", 1)[0]
    for gate in ("individual and required joint results", "no existing hold",
                 "original report locators", "at most once per immutable round packet",
                 "verified restricted route", "only to the calling session",
                 "No additional review, research, or retry"):
        assert gate in bundle

    polish = (ROOT / "skills/polish/SKILL.md").read_text()
    _, rest = polish.split("Only complete rounds on unchanged inputs count toward approval", 1)
    view, owned = rest.split("4. Match findings by defect and requirement.", 1)
    assert "private round finalizer" in view
    assert "Polish does not launch a second synthesis" in view
    assert "Use only the original reports" in view
    assert "5. Select fixes" in owned and "Synthesize" not in owned


def test_findings_anchor_by_stable_id_and_revision_not_display_title():
    """Paper fixture: collisions and renames cannot merge or rehabilitate stale findings."""
    data = json.loads((ROOT / "tests/fixtures/ironclad-synthesis/anchor-round.json").read_text())
    accepted = {(f["id"], f["revision"]): (f["report"], f["line"], f["class"]) for f in data["findings"]}

    def resolve(finding):
        if finding["revision"] != data["reviewed_head"]:
            return None
        return accepted.get((finding["id"], finding["revision"]))

    required, advisory = data["findings"]
    assert required["title"] == advisory["title"]
    assert resolve(required) == ("individual-a-r2", 4, "required")
    assert resolve(advisory) == ("joint-r2", 9, "advisory")
    assert data["renamed"]["title"] != required["title"]
    assert resolve(data["renamed"]) == resolve(required)
    assert resolve(data["stale"]) is None
    handoff = (IRONCLAD / "synthesis-handoff.md").read_text()
    assert "accepted report digest, reviewed revision and exact original" in handoff
    assert "never to a display title or heading" in handoff


def test_review_worker_blinding_does_not_erase_ratified_plan_history():
    review = (ROOT / "skills/review-work/SKILL.md").read_text()
    private = review.split("### Private reviewers for Polish", 1)[1].split("### Finalize", 1)[0]
    assert "synthesized prior verdicts" in private and "Omit the round number" in private
    assert "Supply prior failure cases without labels" in private
    ironclad = (IRONCLAD / "SKILL.md").read_text()
    plans = ironclad.split("## Private plans", 1)[1].split("## Automatic eligibility", 1)[0]
    assert "verified private decision history for locks and reopens" in plans
