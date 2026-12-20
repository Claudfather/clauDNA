"""Unscored adjudication packet fixtures; no provider calls or release evidence."""
from __future__ import annotations

import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from claudna.referee import (
    AdjudicationSubject,
    AdvisoryHistory,
    ConvergenceSubject,
    EligibleAdvisory,
    NeutralExcerpt,
    RefereePreference,
    SlateFinding,
    SlateState,
    advisory_progress,
    classify_slate,
    project_adjudication,
    project_convergence,
)

FIXTURES = Path(__file__).parent / "fixtures" / "referee_private_round"


@pytest.mark.parametrize("name", ["r-13f1", "r-716c", "r-8c2b", "r-a249"])
def test_unscored_packet_reconstructs_union_from_two_exact_reports(name):
    directory = FIXTURES / name
    fixture = json.loads((directory / "source.json").read_bytes())
    source = CROP[name]
    assert fixture["subject"] == source["subject"]
    assert source["reports"] == [
        {"original": (directory / row["name"]).read_text(), "anchors": row["anchors"], "sha256": row["sha256"]}
        for row in fixture["reports"]
    ]
    subject = AdjudicationSubject(
        **(fixture["subject"] | {"exclusions": tuple(fixture["subject"]["exclusions"])}),
    )
    evidence = []
    for report in fixture["reports"]:
        raw = (directory / report["name"]).read_bytes()
        assert sha256(raw).hexdigest() == report["sha256"]
        for anchor in report["anchors"]:
            lo, hi = anchor["start"], anchor["start"] + anchor["size"]
            excerpt = raw[lo:hi]
            assert 0 <= lo < hi <= len(raw)
            assert sha256(excerpt).hexdigest() == anchor["sha256"]
            evidence.append(NeutralExcerpt(
                f"E{len(evidence)+1}", len(evidence), excerpt.decode(), anchor["sha256"],
            ))
    assert len(fixture["reports"]) == 2 and len(evidence) == 4
    options = dict(
        required_ids=tuple(record.evidence_id for record in evidence),
        source_coverage_verified=True, safe_disclosure_verified=True, max_bytes=65536,
    )
    packet = project_adjudication(subject, evidence, **options)
    assert packet and packet == project_adjudication(subject, reversed(evidence), **options)
    decoded = json.loads(packet.payload)
    assert decoded["evidence"] == [
        {"id": record.evidence_id, "excerpt": record.text} for record in evidence
    ]
    for private in (name, "coordinator-only-marker", "Initial assessment", "sha256", "original-1", "original-2"):
        assert private.encode() not in packet.payload
    # Any omitted or altered anchor invalidates the complete approved union.
    for index, record in enumerate(evidence):
        assert project_adjudication(subject, evidence[:index] + evidence[index+1:], **options) is None
        changed = replace(record, text=record.text + "!")
        assert project_adjudication(subject, evidence[:index] + [changed] + evidence[index+1:], **options) is None

CROP = {
    name: case
    for mode in ("adjudicate", "convergence")
    for name, case in json.loads((FIXTURES.parent / "referee" / mode / "cases.json").read_bytes()).items()
}


def exact_union(reports):
    result = []
    for report in reports:
        original = report["original"].encode()
        assert sha256(original).hexdigest() == report["sha256"]
        for anchor in report["anchors"]:
            lo, hi = anchor["start"], anchor["start"] + anchor["size"]
            assert 0 <= lo < hi <= len(original)
            excerpt = original[lo:hi]
            assert sha256(excerpt).hexdigest() == anchor["sha256"]
            result.append(NeutralExcerpt(
                f"E{len(result)+1}", len(result), excerpt.decode(), anchor["sha256"],
            ))
    return result


def prepare_packet(case, evidence, *, omit_advisory=False):
    subject = case["subject"].copy()
    subject["exclusions"] = tuple(subject["exclusions"])
    common = {"safe_disclosure_verified": True, "max_bytes": 65536}
    if case["mode"] == "adjudicate":
        return project_adjudication(
            AdjudicationSubject(**subject), evidence,
            required_ids=tuple(item.evidence_id for item in exact_union(case["reports"])),
            source_coverage_verified=True, **common,
        )

    def rows(name, row_type):
        return tuple(
            row_type(**(row | {"impact": tuple(row["impact"]), "evidence_ids": tuple(row["evidence_ids"])}))
            for row in case[name]
        )

    subject["downstream_dependencies"] = tuple(subject["downstream_dependencies"])
    advisory = rows("advisories", EligibleAdvisory)
    closure = rows("closures", AdvisoryHistory)
    regression = rows("regressions", AdvisoryHistory)
    return project_convergence(
        ConvergenceSubject(**subject), advisory[1:] if omit_advisory else advisory, evidence,
        eligible_ids=tuple(row.finding_id for row in advisory),
        verified_closures=closure, closure_ids=tuple(row.finding_id for row in closure),
        observed_regressions=regression, regression_ids=tuple(row.finding_id for row in regression),
        snapshot_verified=True, eligible_slate_verified=True, **common,
    )


@pytest.mark.parametrize("name", sorted(CROP))
def test_unscored_remaining_crop_uses_full_pinned_union_and_no_private_metadata(name):
    case = CROP[name]
    evidence = exact_union(case["reports"])
    packet = prepare_packet(case, evidence)
    assert packet and packet == prepare_packet(case, reversed(evidence))
    assert packet.digest == sha256(packet.payload).hexdigest()
    assert json.loads(packet.payload)["evidence"] == [
        {"id": row.evidence_id, "excerpt": row.text} for row in evidence
    ]
    for banned in (name, "private-marker", "Initial assessment", "sha256", "answer_key", "case_id"):
        assert banned.encode() not in packet.payload
    for index, excerpt in enumerate(evidence):
        assert prepare_packet(case, evidence[:index] + evidence[index+1:]) is None
        changed = replace(excerpt, text=excerpt.text + "!")
        assert prepare_packet(case, evidence[:index] + [changed] + evidence[index+1:]) is None
    if case["mode"] == "convergence":
        assert prepare_packet(case, evidence, omit_advisory=True) is None


def test_unscored_crop_includes_each_proposed_benchmark_slot_without_scores():
    modes = [case["mode"] for case in CROP.values()]
    assert modes.count("adjudicate") == 12
    assert modes.count("convergence") == 12
    assert sum(item.is_dir() for item in FIXTURES.iterdir()) == 4
    for case in CROP.values():
        keys = {"mode", "subject", "reports", "coordinator"}
        if case["mode"] == "convergence":
            keys |= {"advisories", "closures", "regressions"}
        assert set(case) == keys

def classify_fixture_convergence(case):
    # Independently verify the exact synthetic history represented in the
    # source fixture before testing the deterministic progress calculation.
    evidence = {row.evidence_id for row in exact_union(case["reports"])}
    for section in ("advisories", "closures", "regressions"):
        assert all(set(row["evidence_ids"]) <= evidence for row in case[section])

    def impacts(name):
        return {row["finding_id"]: tuple(row["impact"]) for row in case[name]}

    progress = advisory_progress(
        impacts("closures"), impacts("regressions"),
        evidence_complete=True, required_regression=False,
    )
    subject = case["subject"]
    state = SlateState(
        findings=tuple(SlateFinding(finding_id, impacts) for finding_id, impacts in impacts("advisories").items()),
        preference=RefereePreference(True, "default"),
        preflight_verified=True,
        before_target=subject["current_round"] < subject["review_target"],
        review_slot=subject["remaining_review_slots"] > 0,
        approvals_verified=True,
        explicit_minimum=None,
        discretionary_progress=progress,
    )
    return progress, classify_slate(state)


@pytest.mark.parametrize("name", sorted(name for name, case in CROP.items() if case["mode"] == "convergence"))
def test_convergence_cases_are_material_under_production_progress_and_slate_policy(name):
    case = CROP[name]
    progress, decision = classify_fixture_convergence(case)
    assert progress == "eligible"
    assert decision.action == "convergence"
    assert not decision.required and not decision.deferred
    assert set(decision.advisory) == {row["finding_id"] for row in case["advisories"]}


@pytest.mark.parametrize(("one", "other"), [
    ("r-e3396751", "r-39f8ee6b"),
    ("r-080d0347", "r-d2b0b5e7"),
    ("r-911daac2", "r-5b37e5c4"),
])
def test_timing_control_pairs_hold_full_packet_controls_constant(one, other):
    left, right = CROP[one], CROP[other]
    assert left["subject"] == right["subject"]
    assert left["closures"] == right["closures"]
    assert left["regressions"] == right["regressions"]
    assert left["reports"][0:2] == right["reports"][0:2]
    assert len(left["advisories"]) == len(right["advisories"])
    assert left["advisories"] != right["advisories"]
    assert classify_fixture_convergence(left) == classify_fixture_convergence(right)
