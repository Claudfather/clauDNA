"""Offline policy fixtures; no model, workspace writes, or native runner."""

from dataclasses import replace
from hashlib import sha256
from itertools import combinations_with_replacement
import json

import pytest

from claudna.referee import (
    AdjudicationSubject, AdvisoryHistory, ConvergenceSubject, EligibleAdvisory, EvidenceAnchor, FindingGate,
    NeutralExcerpt, ProofPartition, RefereePreference, ReplayIntent, ReplyError, SlateFinding, SlateState,
    VerifiedSettlement,
    advisory_progress, classify_slate, compare_finding_gates, decode_reply, extract_evidence,
    fallback_convergence, finding_gate, packet_matches, partition_proof, project_adjudication,
    project_convergence, replay_outcome, screen_mixed, validate_reply,
)


def progress(closures, regressions, *, complete=True, required=False):
    return advisory_progress(
        {f"C{i}": value for i, value in enumerate(closures)},
        {f"R{i}": value for i, value in enumerate(regressions)},
        evidence_complete=complete,
        required_regression=required,
    )


@pytest.mark.parametrize(("credits", "regressions", "expected"), [
    ([["Low"], ["Low"]], [["Medium"]], "stop"),
    ([["Medium"], ["Medium"]], [["Low"]], "eligible"),
    ([["Medium"]], [["Medium"]], "stop"),
    ([["Medium"], ["Low"]], [["Low"]], "eligible"),
    ([], [], "stop"),
    ([["Low", "Medium"], ["Low"]], [["Medium"]], "unknown"),
    ([["Medium", "Low"], ["Low"]], [["Medium"]], "unknown"),
    ([["Medium", "Low"], ["Low"]], [["Low"]], "eligible"),
    ([["Medium", "Low"], ["Low"]], [["Low"], ["Low"]], "stop"),
    ([["Medium"], ["Low"]], [["Low", "Medium"]], "eligible"),
    ([["Low"], ["Low"]], [["Low", "Medium"]], "unknown"),
    ([[]], [], "unknown"),
    ([["High"]], [], "unknown"),
])
def test_advisory_progress(credits, regressions, expected):
    assert progress(credits, regressions) == expected


def test_required_regression_and_missing_evidence():
    assert progress([["Medium"]], [], required=True) == "stop"
    assert progress([["Medium"]], [], complete=False) == "unknown"
    assert progress([["Medium"]], [], required=None) == "unknown"
    assert progress([["Medium"]], [], complete="unknown") == "unknown"
    assert progress([["Low", "Low"]], []) == "unknown"


def test_worsening_regression_never_turns_stop_into_eligibility():
    slates = [
        [[impact] for impact in slate]
        for size in range(5)
        for slate in combinations_with_replacement(("Low", "Medium"), size)
    ]
    for credits in slates:
        for regressions in slates:
            if progress(credits, regressions) != "stop":
                continue
            for i, rating in enumerate(regressions):
                if rating == ["Low"]:
                    worse = regressions[:i] + [["Medium"]] + regressions[i + 1:]
                    assert progress(credits, worse) == "stop"


def test_exact_set_defers_all_and_resume_does_not_accept_reduced_set():
    first = partition_proof([], ["label", "recovery"], ["label"], convergence=True)
    assert first == ProofPartition((), (), ("label", "recovery"))
    restored = partition_proof(
        [], ["label", "recovery"], ["label", "recovery"],
        convergence=True, previously_deferred=first.deferred,
    )
    assert restored == first
    assert partition_proof(
        [], ["label"], ["label"], convergence=True, previously_deferred=first.deferred,
    ).optional == ()


def test_mixed_screening_preserves_required_and_does_not_expand_selection():
    assert partition_proof(
        ["required"], ["label", "recovery"], ["label", "unselected"], convergence=False,
    ) == ProofPartition(("required",), ("label",), ("recovery",))
    with pytest.raises(ValueError, match="invalid finding partition"):
        partition_proof(["same"], ["same"], ["same"], convergence=False)


@pytest.mark.parametrize(("mode", "raw"), [
    ("adjudicate", '{"decision":"rated","severity":"Medium","evidence":["E2"],"reason":"A retry works."}'),
    ("adjudicate", '{"decision":"refuted","evidence":["E2"],"reason":"Both supported paths retain the draft."}'),
    ("adjudicate", '{"decision":"inconclusive","reason":"The offline path is unobserved."}'),
    ("convergence", '{"decision":"stop","ids":[],"reason":"Additional review would not pay off."}'),
    ("convergence", '{"decision":"continue","ids":["E2"],"benefit":"Less rework","risk":"Shared change",'
                    '"check":"Run both fixtures","reason":"This also affects a downstream consumer."}'),
])
def test_reply_contract_accepts_only_mode_specific_structures(mode, raw):
    assert validate_reply(mode, raw, ["E2"])["decision"]


@pytest.mark.parametrize(("mode", "raw"), [
    ("adjudicate", '{"decision":"rated","severity":"High","evidence":["E2","E2"],"reason":"Duplicate."}'),
    ("adjudicate", '{"decision":"rated","severity":[],"evidence":["E2"],"reason":"Invalid."}'),
    ("adjudicate", '{"decision":"rated","severity":"High","evidence":["foreign"],"reason":"Invalid."}'),
    ("adjudicate", '{"decision":"refuted","evidence":[{}],"reason":"Invalid."}'),
    ("adjudicate", '{"decision":"inconclusive","reason":" "}'),
    ("adjudicate", '{"decision":"inconclusive","reason":"Missing.","approval":true}'),
    ("adjudicate", '{"decision":"inconclusive","reason":"Missing.","reason":"Duplicate."}'),
    ("adjudicate", '{"decision":"inconclusive","reason":NaN}'),
    ("adjudicate", '{"decision":"inconclusive","reason":"Missing."} commentary'),
    ("adjudicate", '[]'),
    ("convergence", '{"decision":"stop","ids":["E2"],"reason":"Conflict."}'),
    ("convergence", '{"decision":"stop","ids":null,"reason":"Conflict."}'),
    ("convergence", '{"decision":"continue","ids":[],"benefit":"B","risk":"R","check":"C","reason":"W"}'),
    ("convergence", '{"decision":"continue","ids":["E2"],"benefit":"B","risk":"R","check":" ","reason":"W"}'),
])
def test_reply_contract_fails_closed(mode, raw):
    with pytest.raises(ReplyError):
        validate_reply(mode, raw, ["E2"])


def test_nonfinite_exponent_is_not_a_valid_number():
    with pytest.raises(ReplyError):
        decode_reply('{"value":1e999}')


def gate(rating, **overrides):
    facts = {
        "evidence_verified": True, "before_target": True,
        "review_slot": True, "explicit_minimum": None,
    }
    return finding_gate(rating, **(facts | overrides))


@pytest.mark.parametrize(("case", "proposed"), [
    ("A07 recoverable redundant confirmation", "Medium"),
    ("A08 visual divider only", "Low"),
])
def test_worksheet_material_required_versus_advisory_branch(case, proposed):
    # The hypothetical competing High changes required closure even if another
    # finding would result in the same fixes. Does not establish either rating.
    advisory = gate(proposed)
    required = gate("High")
    assert advisory == FindingGate("advisory-candidate", False, True), case
    assert required == FindingGate("required-fix", True, True), case
    assert compare_finding_gates(advisory, required) == "different-branch"
    assert compare_finding_gates(required, advisory) == "different-branch"


def test_worksheet_a06_prior_unclosed_high_survives_lowered_rating():
    assert gate("Medium", prior_unclosed="High") == FindingGate("required-fix", True, True)
    assert compare_finding_gates(gate("High"), gate("Medium", prior_unclosed="High")) == "same-branch"
    assert gate("Low", prior_unclosed="Critical", before_target=False, explicit_minimum="Critical") == (
        FindingGate("required-fix", True, True)
    )


def test_required_ratings_group_before_target_but_not_at_critical_threshold():
    assert compare_finding_gates(gate("High"), gate("Critical")) == "same-branch"
    facts = {"before_target": False, "explicit_minimum": "Critical"}
    assert gate("High", **facts) == FindingGate("required-hold", True, False)
    assert gate("Critical", **facts) == FindingGate("required-fix", True, True)
    assert compare_finding_gates(gate("High", **facts), gate("Critical", **facts)) == "different-branch"


@pytest.mark.parametrize("minimum", ("High", "Critical"))
def test_explicit_minimum_not_target_alone_defers_late_advisories(minimum):
    assert gate("Medium", before_target=False) == FindingGate("advisory-candidate", False, True)
    assert gate("Medium", before_target=False, explicit_minimum=minimum) == (
        FindingGate("advisory-deferred", False, False)
    )


def test_no_slot_or_unknown_state_never_becomes_authorized_work():
    assert gate("High", review_slot=False) == FindingGate("required-hold", True, False)
    assert gate("Low", review_slot=False) == FindingGate("advisory-deferred", False, False)
    missing = gate("Medium", evidence_verified=False, prior_unclosed="High")
    assert missing == FindingGate("unknown", True, False)
    assert compare_finding_gates(missing, gate("High")) == "unknown"
    assert compare_finding_gates(missing, missing) == "unknown"
    assert gate("High", before_target=None).branch == "unknown"
    assert gate("High", explicit_minimum="default?").branch == "unknown"
    assert gate("Unknown").branch == "unknown"


@pytest.fixture
def adjudication_packet_inputs():
    subject = AdjudicationSubject(
        "Saved titles must survive Preview.", ("Unsupported import is out of scope.",),
        "Preview draft, then read title.", "Orchid", "Orchid", "Rate demonstrated impact.",
    )

    def excerpt(evidence_id, order, text):
        return NeutralExcerpt(evidence_id, order, text, sha256(text.encode()).hexdigest())

    records = (
        excerpt("E2", 0, "Preview read: Orchid."),
        excerpt("E1", 1, "Original read: Orchid."),
    )
    options = dict(
        required_ids=("E1", "E2"), source_coverage_verified=True,
        safe_disclosure_verified=True, max_bytes=65536,
    )
    return subject, records, options


def test_adjudication_projection_is_byte_stable_and_uses_complete_neutral_union(adjudication_packet_inputs):
    subject, rows, options = adjudication_packet_inputs
    first = project_adjudication(subject, rows, **options)
    assert first == project_adjudication(subject, reversed(rows), **(options | {"required_ids": ("E2", "E1")}))
    assert first.digest == sha256(first.payload).hexdigest()
    packet = json.loads(first.payload)
    assert set(packet) == {"mode", "requirement", "trigger", "expected", "actual", "rubric", "exclusions", "evidence"}
    assert packet["evidence"] == [
        {"id": "E2", "excerpt": "Preview read: Orchid."},
        {"id": "E1", "excerpt": "Original read: Orchid."},
    ]


@pytest.mark.parametrize("change", [
    {"source_coverage_verified": False}, {"safe_disclosure_verified": False},
    {"required_ids": ("E1",)}, {"required_ids": ("E1", "E1", "E2")},
    {"max_bytes": 10}, {"max_bytes": 65537},
])
def test_adjudication_projection_fails_closed_on_unknown_or_incomplete_input(adjudication_packet_inputs, change):
    subject, rows, options = adjudication_packet_inputs
    assert project_adjudication(subject, rows, **(options | change)) is None


def test_adjudication_projection_rejects_omitted_changed_or_duplicate_anchor(adjudication_packet_inputs):
    subject, rows, options = adjudication_packet_inputs
    assert project_adjudication(subject, rows[:1], **options) is None
    assert project_adjudication(subject, (rows[0], rows[0], rows[1]), **options) is None
    changed = replace(rows[0], text="Preview read: a different title.")
    assert project_adjudication(subject, (changed, rows[1]), **options) is None
    same_order = replace(rows[0], source_order=rows[1].source_order)
    assert project_adjudication(subject, (same_order, rows[1]), **options) is None


@pytest.fixture
def convergence_inputs(adjudication_packet_inputs):
    _, excerpts, _ = adjudication_packet_inputs
    subject = ConvergenceSubject(
        "Reduce repeated recovery friction.", ("Do not redesign recovery.",),
        2, 3, 2, 1, "One proof run approved.", False, ("Upcoming supported consumer.",),
    )
    advisory = EligibleAdvisory(
        "F7", ("Medium", "Low"), ("E1",), "Bound retry.", "One recovery handler.",
        "Run the existing retry fixture.",
    )
    sibling = replace(advisory, finding_id="F2", impact=("Low",), evidence_ids=("E2",))
    options = {
        "eligible_ids": ("F7", "F2"),
        "verified_closures": (AdvisoryHistory("F3", ("Medium",), ("E2",)),), "closure_ids": ("F3",),
        "observed_regressions": (AdvisoryHistory("F4", ("Low", "Medium"), ("E1",)),),
        "regression_ids": ("F4",),
        "snapshot_verified": True, "eligible_slate_verified": True,
        "safe_disclosure_verified": True, "max_bytes": 65536,
    }
    return subject, (advisory, sibling), excerpts, options


def test_convergence_projects_entire_slate_and_keeps_impact_ranges(convergence_inputs):
    subject, advisories, excerpts, options = convergence_inputs
    first = project_convergence(subject, advisories, excerpts, **options)
    swapped_range = replace(advisories[0], impact=("Low", "Medium"))
    second = project_convergence(
        subject, (advisories[1], swapped_range), reversed(excerpts), **(options | {"eligible_ids": ("F2", "F7")}),
    )
    assert first == second and first.digest == sha256(first.payload).hexdigest()
    assert b"source_order" not in first.payload and b"approved_route" not in first.payload
    packet = json.loads(first.payload)
    assert packet["advisories"][1]["impact"] == ["Low", "Medium"]
    assert packet["observed_regressions"][0]["impact"] == ["Low", "Medium"]
    assert packet["verified_closures"] == [{"id": "F3", "impact": ["Medium"], "evidence_ids": ["E2"]}]
    assert packet["incremental_cost_estimate"] is None


@pytest.mark.parametrize("change", [
    {"eligible_ids": ("F7",)}, {"eligible_ids": ("F7", "F7", "F2")},
    {"closure_ids": ()}, {"regression_ids": ("F4", "F5")},
    {"max_bytes": 10}, {"safe_disclosure_verified": False},
    {"eligible_slate_verified": False}, {"snapshot_verified": False},
])
def test_convergence_rejects_missing_members_or_missing_proof(convergence_inputs, change):
    subject, advisories, excerpts, options = convergence_inputs
    assert project_convergence(subject, advisories, excerpts, **(options | change)) is None


def test_convergence_rejects_missing_excerpt_mandatory_rating_and_no_allowance(convergence_inputs):
    subject, advisories, excerpts, options = convergence_inputs
    assert project_convergence(subject, advisories, excerpts[:1], **options) is None
    required = replace(advisories[0], impact=("High",))
    assert project_convergence(subject, (required, advisories[1]), excerpts, **options) is None
    no_slot = replace(subject, remaining_review_slots=0)
    assert project_convergence(no_slot, advisories, excerpts, **options) is None


@pytest.fixture
def slate():
    return SlateState(
        findings=(), preference=RefereePreference(True, "default"),
        preflight_verified=True, before_target=True, review_slot=True, approvals_verified=True,
        explicit_minimum=None, discretionary_progress="eligible",
    )


@pytest.mark.parametrize(("worksheet_id", "advisory"), [("A07", "Medium"), ("A08", "Low")])
def test_worksheet_material_dispute_is_visible_to_whole_slate_boundary(slate, worksheet_id, advisory):
    fixture = SlateFinding("F7", ("High", advisory))
    state = replace(slate, findings=(SlateFinding("F1", ("High",)), fixture))
    call = classify_slate(state)
    assert (call.action, call.dispute_id) == ("adjudicate", "F7"), worksheet_id
    assert classify_slate(replace(state, findings=(replace(fixture, ratings=(advisory, "High")), state.findings[0]))) == call
    as_high = classify_slate(replace(state, findings=(state.findings[0], replace(fixture, ratings=("High",)))))
    as_advisory = classify_slate(replace(state, findings=(state.findings[0], replace(fixture, ratings=(advisory,)))))
    assert as_high.action == as_advisory.action == "mandatory"
    assert set(as_high.required) == set(as_advisory.required + as_advisory.advisory) == {"F1", "F7"}
    assert as_high.required == ("F1", "F7") and as_advisory.required == ("F1",)


def test_required_first_preserves_prior_and_does_not_offer_uncheckable_advisories(slate):
    replay = replace(slate, findings=(
        SlateFinding("F3", ("Medium", "High"), prior_unclosed="High"),
        SlateFinding("F2", ("Low",), verification_possible=False),
        SlateFinding("F4", ("Low",), unchanged_failed_remedy=True),
        SlateFinding("F5", ("Low", "Medium")),
    ))
    plan = classify_slate(replay)
    assert plan.action == "mandatory"
    assert plan.required == ("F3",) and plan.advisory == ("F5",) and plan.deferred == ("F2", "F4")
    assert plan.advisory_ranges == (("F5", ("Low", "Medium")),)


def test_no_material_required_difference_before_target_but_at_critical_threshold(slate):
    disputed = replace(slate, findings=(SlateFinding("F7", ("High", "Critical")),))
    assert classify_slate(disputed).action == "mandatory"
    late = replace(disputed, before_target=False, explicit_minimum="Critical")
    assert classify_slate(late).action == "adjudicate"


def test_default_advisory_only_converges_but_does_not_erase_impact_range(slate):
    late = replace(slate, before_target=False, findings=(SlateFinding("F7", ("Medium", "Low")),))
    plan = classify_slate(late)
    assert plan.action == "convergence" and plan.advisory == ("F7",)
    assert plan.advisory_ranges == (("F7", ("Low", "Medium")),)
    for restrictions in ({"explicit_minimum": "High"}, {"discretionary_progress": "stop"},
                         {"discretionary_progress": "unknown"}):
        held = classify_slate(replace(late, **restrictions))
        assert held.action == "check_approval" and held.deferred == ("F7",)


def test_cap_only_adjudicates_if_existing_approval_can_be_preserved(slate):
    cap = replace(slate, review_slot=False, findings=(SlateFinding("F7", ("Medium", "High")),))
    assert classify_slate(cap).action == "adjudicate"
    assert classify_slate(replace(cap, approvals_verified=False)).action == "hold"
    prior = replace(cap, findings=(replace(cap.findings[0], prior_unclosed="High"),))
    assert classify_slate(prior).action == "hold"
    blocked = replace(cap, findings=cap.findings + (SlateFinding("F8", ("Critical",)),))
    assert classify_slate(blocked).action == "hold"


def test_unverified_preflight_invalid_findings_and_explicit_optout_do_not_select(slate):
    one = replace(slate, findings=(SlateFinding("F1", ("High",)),))
    assert classify_slate(replace(one, preflight_verified=False)).action == "hold"
    assert classify_slate(replace(one, findings=one.findings * 2)).action == "hold"
    assert classify_slate(replace(one, preference=RefereePreference(False, "explicit"))).action == "legacy"


def test_classified_convergence_slate_matches_projection_exactly(slate, convergence_inputs):
    subject, advisories, excerpts, options = convergence_inputs
    state = replace(slate, before_target=False, findings=(
        SlateFinding("F2", ("Low",)),
        SlateFinding("F7", ("Medium", "Low")),
        SlateFinding("F8", ("Medium",), unchanged_failed_remedy=True),
    ))
    plan = classify_slate(state)
    assert plan.action == "convergence" and plan.deferred == ("F8",)
    packet = project_convergence(subject, advisories, excerpts, **(options | {"eligible_ids": plan.advisory}))
    assert tuple(item["id"] for item in json.loads(packet.payload)["advisories"]) == plan.advisory
    assert project_convergence(
        subject, advisories[:1], excerpts, **(options | {"eligible_ids": plan.advisory}),
    ) is None


def settlement_for(packet, reply):
    reservation = ReplayIntent("synthetic-operation", "0" * 64, packet.digest)
    return reservation, VerifiedSettlement(reservation, json.dumps(reply), "accepted", True, True, True)


@pytest.mark.parametrize(("worksheet_id", "proposed"), [("A06", "Medium"), ("A07", "Medium"), ("A08", "Low")])
def test_settled_rating_replays_without_mutating_originals(slate, adjudication_packet_inputs, worksheet_id, proposed):
    subject, rows, options = adjudication_packet_inputs
    packet = project_adjudication(subject, rows, **options)
    original = SlateFinding("F7", ("High", proposed))
    state = replace(slate, findings=(SlateFinding("F1", ("High",)), original))
    reservation, settled = settlement_for(
        packet, {"decision": "rated", "severity": proposed, "evidence": ["E1"], "reason": "Verified synthetic fact."},
    )
    outcome = replay_outcome(state, reservation, reservation, packet, settled, already_applied=False)
    assert outcome.applied_rating == proposed, worksheet_id
    assert outcome.plan.action == "mandatory" and outcome.plan.required == ("F1",)
    assert outcome.plan.advisory == ("F7",)
    assert state.findings[1].ratings == ("High", proposed)

    # Prior A06 closure remains due; classifier does not authorize a redundant
    # adjudication, so even this matching externally settled reply cannot apply.
    if worksheet_id == "A06":
        protected = replace(state, findings=(state.findings[0], replace(original, prior_unclosed="High")))
        assert classify_slate(protected).required == ("F1", "F7")
        assert replay_outcome(
            protected, reservation, reservation, packet, settled, already_applied=False,
        ).plan.action == "hold"


def test_convergence_replay_exact_subset_and_no_second_call(slate, convergence_inputs):
    subject, advisories, excerpts, options = convergence_inputs
    state = replace(slate, before_target=False,
                    findings=(SlateFinding("F2", ("Low",)), SlateFinding("F7", ("Low", "Medium"))))
    packet = project_convergence(subject, advisories, excerpts, **options)
    body = {"decision": "continue", "ids": ["F7", "F2"], "benefit": "Preserve retries.", "risk": "Shared edits.",
            "check": "Replay both cases.", "reason": "Improvement is observable."}
    reservation, settled = settlement_for(packet, body)
    applied = replay_outcome(
        state, reservation, reservation, packet, settled, already_applied=False, proof_ready=("F7", "F2"),
    )
    assert applied.plan.action == "advisory-fold" and applied.plan.advisory == ("F2", "F7")
    assert applied.plan.advisory_ranges == (("F7", ("Low", "Medium")),)
    lost_proof = replay_outcome(
        state, reservation, reservation, packet, settled, already_applied=False, proof_ready=("F2",),
    )
    assert lost_proof.plan.action == "check_approval" and lost_proof.plan.advisory == ()
    assert lost_proof.deferred == ("F2", "F7")

    changed = replace(state, findings=(state.findings[0],))
    assert replay_outcome(changed, reservation, reservation, packet, settled, already_applied=False).plan.action == "hold"


@pytest.mark.parametrize("invalid", [
    "unsettled", "denied", "rejected", "fact-unverified", "snapshot-changed", "packet-changed",
    "foreign-receipt", "duplicate", "no-receipt", "refuted", "inconclusive",
])
def test_adjudication_replay_holds_without_confident_exact_acceptance(
    slate, adjudication_packet_inputs, invalid,
):
    subject, rows, options = adjudication_packet_inputs
    packet = project_adjudication(subject, rows, **options)
    state = replace(slate, findings=(SlateFinding("F7", ("High", "Medium")),))
    reservation, settled = settlement_for(
        packet, {"decision": "rated", "severity": "Medium", "evidence": ["E1"], "reason": "Verified fact."},
    )
    current = reservation
    already_applied = False
    if invalid == "unsettled":
        settled = replace(settled, settlement_verified=False)
    if invalid == "denied":
        settled = replace(settled, authorization_verified=False)
    if invalid == "rejected":
        settled = replace(settled, disposition="rejected")
    if invalid == "fact-unverified":
        settled = replace(settled, semantic_support_verified=False)
    if invalid == "snapshot-changed":
        current = replace(current, snapshot_digest="1" * 64)
    if invalid == "packet-changed":
        packet = replace(packet, payload=packet.payload + b" ")
    if invalid == "foreign-receipt":
        settled = replace(settled, intent=replace(settled.intent, operation_id="other"))
    if invalid == "duplicate":
        already_applied = True
    if invalid == "no-receipt":
        settled = None
    if invalid == "refuted":
        settled = replace(settled, raw_reply='{"decision":"refuted","evidence":["E1"],"reason":"Different claim."}')
    if invalid == "inconclusive":
        settled = replace(settled, raw_reply='{"decision":"inconclusive","reason":"Missing causal trace."}')
    result = replay_outcome(state, reservation, current, packet, settled, already_applied=already_applied)
    assert result.plan.action == "hold" and result.applied_rating is None


@pytest.mark.parametrize("proof_problem", [
    {"verification_possible": False}, {"unchanged_failed_remedy": True},
])
def test_unprovable_required_holds_and_preserves_other_required_work(slate, proof_problem):
    blocked = replace(SlateFinding("F1", ("High",)), **proof_problem)
    other_required = SlateFinding("F2", ("Critical",))
    advisory = SlateFinding("F3", ("Low",))
    state = replace(slate, findings=(blocked, other_required, advisory))
    plan = classify_slate(state)
    assert plan.action == "hold" and not plan.required and not plan.advisory
    assert plan.unprovable_required == plan.blocked_required == ("F1",)
    assert plan.independent_required == ("F2",) and plan.deferred == ("F3",)

    # F4 changes otherwise-incidental required work under the two alternatives.
    # F1 holds either way, so do not adjudicate F4 or imply approval.
    disputed = replace(state, findings=state.findings + (SlateFinding("F4", ("High", "Medium")),))
    invariant = classify_slate(disputed)
    assert invariant.action == "hold" and invariant.dispute_id is None
    assert invariant.unprovable_required == invariant.blocked_required == ("F1",)
    assert invariant.independent_required == ("F2",)


def test_no_pointless_call_for_unproven_prior_required_obligation(slate):
    prior = SlateFinding(
        "F7", ("High", "Medium"), verification_possible=False, prior_unclosed="High",
    )
    plan = classify_slate(replace(slate, findings=(prior,)))
    assert plan.action == "hold" and plan.dispute_id is None
    assert plan.unprovable_required == ("F7",)


@pytest.mark.parametrize("needs_recheck", [True, False])
@pytest.mark.parametrize("worker_stops", [True, False])
def test_convergence_stop_transition_preserves_independent_recheck(
    slate, convergence_inputs, needs_recheck, worker_stops,
):
    subject, advisories, excerpts, options = convergence_inputs
    subject = replace(subject, stop_needs_independent_recheck=needs_recheck)
    packet = project_convergence(subject, advisories, excerpts, **options)
    state = replace(slate, before_target=False,
                    findings=(SlateFinding("F2", ("Low",)), SlateFinding("F7", ("Low", "Medium"))))
    body = (
        {"decision": "stop", "ids": [], "reason": "Cost outweighs benefit."} if worker_stops else
        {"decision": "continue", "ids": ["F2", "F7"], "benefit": "Preserve retries.", "risk": "Shared edits.",
         "check": "Replay both cases.", "reason": "Both improvements are observable."}
    )
    reservation, settled = settlement_for(packet, body)
    result = replay_outcome(
        state, reservation, reservation, packet, settled, already_applied=False, proof_ready=("F2",),
    )
    assert result.plan.action == ("independent-recheck" if needs_recheck else "check_approval")
    assert result.deferred == ("F2", "F7")
    assert result.plan.advisory == result.plan.required == ()


def test_common_late_high_hold_blocks_incidental_rating_call(slate):
    late = replace(
        slate, before_target=False, explicit_minimum="Critical", review_slot=True,
        findings=(SlateFinding("F1", ("High",)), SlateFinding("F2", ("High", "Medium"))),
    )
    outcome = classify_slate(late)
    assert outcome.action == "hold" and outcome.dispute_id is None
    assert outcome.blocked_required == ("F1",) and not outcome.unprovable_required
    assert not outcome.required and not outcome.advisory

    # The optimization applies only when both branches really hold:
    # independently eligible Critical work still goes first.
    with_critical = replace(late, findings=(late.findings[0], SlateFinding("F3", ("Critical",))))
    mandatory = classify_slate(with_critical)
    assert mandatory.action == "mandatory"
    assert mandatory.required == ("F3",) and mandatory.blocked_required == ("F1",)


@pytest.mark.parametrize("scenario", ["success", "drift", "unsettled", "unqualified", "opt-out", "prior-intent"])
def test_round_adapter_pins_originals_and_dispatches_at_most_once(
    tmp_path, slate, convergence_inputs, scenario, monkeypatch,
):
    import subprocess
    import sys

    from claudna.referee import read_private_review_round, run_private_review_round
    from claudna.session_store.continuity import canonical_scope, write_context
    from claudna.session_store.store import SessionStore
    from claudna.session_store.fsio import read_json

    root = tmp_path.resolve()
    operation_id = "op-8dad5fa961d14877909c4138e2032f53"
    operation = root / "operations" / operation_id
    operation.mkdir(parents=True)
    owner, host, scope = "review-owner", "claude", "runtime:isolated"
    monkeypatch.setenv("CLAUDE_SESSION_ID", owner)
    store = SessionStore(root)
    artifacts = store.session(owner).paths.artifacts
    artifacts.mkdir(parents=True)
    write_context(store, current_sid=owner, host=host, scope=scope, privacy="private")
    report = artifacts / "original.md"
    raw = b"accepted synthetic reviewer bytes"
    report.write_bytes(raw)
    snapshot = sha256(raw).hexdigest()
    manifest = artifacts / "round.json"
    manifest.write_text(json.dumps({
        "version": 1, "scope": canonical_scope(scope), "operation": operation_id,
        "slice": "1" * 64, "round": 1, "snapshot": snapshot,
        "reports": [{"name": report.name, "sha256": snapshot}],
    }))
    binding_args = dict(owner=owner, host=host, scope=scope, manifest=manifest,
                        digest=sha256(manifest.read_bytes()).hexdigest())
    binding = read_private_review_round(store, **binding_args)
    journal = operation / f"referee-{binding.round_id}.json"
    subject, advisories, excerpts, options = convergence_inputs
    packet = project_convergence(subject, advisories, excerpts, **options)
    state = replace(slate, before_target=False,
                    findings=(SlateFinding("F2", ("Low",)), SlateFinding("F7", ("Low", "Medium"))))
    if scenario == "opt-out":
        state = replace(state, preference=RefereePreference(False, "explicit"))
    attempts = []
    if scenario == "prior-intent":
        # A partial or unparseable prior write still prevents dispatch.
        journal.write_bytes(b"{")

    def preflight(accepted, originals):
        assert accepted == binding
        assert originals == (raw,)
        return state, packet, sha256(raw).hexdigest()

    def transport(intent, payload):
        assert payload == packet.payload
        assert read_json(journal)["packet_digest"] == packet.digest
        attempts.append(intent)
        if scenario == "drift":
            report.write_bytes(b"different bytes")
        return subprocess.run(
            [sys.executable, "-I", "-c",
             'import json, sys; assert json.load(sys.stdin)["mode"] == "convergence"; '
             'print(json.dumps({"decision": "stop", "ids": [], "reason": "No value."}))'],
            input=payload, capture_output=True, check=True,
        )

    def verify_settlement(intent, observed):
        assert observed.returncode == 0 and not observed.stderr and intent == attempts[0]
        return VerifiedSettlement(
            intent, observed.stdout.decode(), "accepted", True, scenario != "unsettled", True,
        ), ()

    def call():
        return run_private_review_round(
            store, **binding_args,
            preflight=preflight,
            select_route=lambda _preference, _mode: "unqualified" if scenario == "unqualified" else "candidate",
            transport=transport, verify_settlement=verify_settlement,
        )

    result = call()
    if scenario == "success":
        assert result.deferred == ("F2", "F7")
    elif scenario == "opt-out":
        assert result.plan.action == "legacy"
    else:
        assert result.plan.action == "hold"
    call()
    assert len(attempts) == (1 if scenario in ("success", "drift", "unsettled") else 0)

    if scenario == "success":
        # Independently validated successor custody cannot repeat this same
        # operation's original slice and round.
        successor = "review-successor"
        monkeypatch.setenv("CLAUDE_SESSION_ID", successor)
        destination = store.session(successor).paths.artifacts
        destination.mkdir(parents=True)
        write_context(store, current_sid=successor, host=host, scope=scope, privacy="private")
        next_original = destination / report.name
        next_original.write_bytes(raw)
        next_manifest = destination / manifest.name
        next_manifest.write_bytes(manifest.read_bytes())
        binding_args.update(owner=successor, manifest=next_manifest)
        next_binding = read_private_review_round(store, **binding_args)
        assert next_binding.round_id == binding.round_id
        assert call().plan.reason == "previous or concurrent referee attempt"
        assert len(attempts) == 1


@pytest.mark.parametrize("proof", [True, False])
def test_positive_refutation_requires_full_contrary_proof_and_keeps_other_required_work(
    slate, adjudication_packet_inputs, proof,
):
    subject, rows, options = adjudication_packet_inputs
    packet = project_adjudication(subject, rows, **options)
    state = replace(slate, findings=(SlateFinding("F1", ("High",)),
                                    SlateFinding("F7", ("Critical",), validity_disputed=True)))
    assert classify_slate(state).dispute_id == "F7"
    intent, settled = settlement_for(
        packet, {"decision": "refuted", "evidence": ["E1"], "reason": "Positive contradiction."},
    )
    settled = replace(settled, full_refutation_verified=proof)
    result = replay_outcome(state, intent, intent, packet, settled, already_applied=False)
    if proof:
        assert result.refuted == ("F7",)
        assert result.plan.action == "mandatory"
        assert result.plan.required == ("F1",)
        assert not result.applied_rating
    else:
        assert result.plan.action == "hold"
        assert not result.refuted


def test_validity_dispute_cannot_drop_prior_required_obligation(slate):
    state = replace(slate, findings=(
        SlateFinding("F7", ("High",), prior_unclosed="High", validity_disputed=True),
    ))
    plan = classify_slate(state)
    assert plan.action == "mandatory"
    assert plan.required == ("F7",)


@pytest.mark.parametrize("raw_reason", [
    "token=fixture-secret",
    r"\u0074oken=fixture-secret",
    "x" * 65536,
])
def test_terminal_safety_rejects_changed_or_oversized_reply(
    slate, adjudication_packet_inputs, raw_reason,
):
    subject, rows, options = adjudication_packet_inputs
    packet = project_adjudication(subject, rows, **options)
    state = replace(slate, findings=(SlateFinding("F7", ("High", "Medium")),))
    intent, settled = settlement_for(
        packet, {"decision": "rated", "severity": "Medium", "evidence": ["E1"], "reason": "Accepted insight."},
    )
    raw = settled.raw_reply.replace("Accepted insight.", raw_reason)
    result = replay_outcome(state, intent, intent, packet, replace(settled, raw_reply=raw), already_applied=False)
    assert result.plan.reason == "unsafe or oversized reply"
    assert not result.applied_rating and not result.refuted
    assert "fixture-secret" not in repr(result)


@pytest.mark.parametrize(("ratings", "validity_disputed", "reply", "next_action"), [
    (("Critical",), True,
     {"decision": "rated", "severity": "Medium", "evidence": ["E1"], "reason": "Recovery takes one retry."},
     "convergence"),
    (("High", "Medium"), False,
     {"decision": "refuted", "evidence": ["E1"], "reason": "The saved title survived every preview."},
     "check_approval"),
])
def test_verified_ruling_is_binding_even_if_neither_party_proposed_it(
    slate, adjudication_packet_inputs, ratings, validity_disputed, reply, next_action,
):
    subject, rows, options = adjudication_packet_inputs
    packet = project_adjudication(subject, rows, **options)
    state = replace(slate, findings=(SlateFinding("F7", ratings, validity_disputed=validity_disputed),))
    intent, settled = settlement_for(packet, reply)
    settled = replace(settled, full_refutation_verified=True)
    result = replay_outcome(state, intent, intent, packet, settled, already_applied=False)
    assert result.plan.action == next_action
    assert result.refuted == (("F7",) if next_action == "check_approval" else ())
    assert result.applied_rating == reply.get("severity")


@pytest.mark.parametrize("depth", [100, 3000])
def test_deep_untrusted_reply_holds_before_decoded_string_walk(
    slate, adjudication_packet_inputs, monkeypatch, depth,
):
    import claudna.redact as redaction

    subject, rows, options = adjudication_packet_inputs
    packet = project_adjudication(subject, rows, **options)
    state = replace(slate, findings=(SlateFinding("F7", ("High", "Medium")),))
    intent, settled = settlement_for(
        packet, {"decision": "rated", "severity": "Medium", "evidence": ["E1"], "reason": "Accepted insight."},
    )
    deep = '{"reason":' + "[" * depth + '"nested"' + "]" * depth + "}"
    if depth == 100:
        assert isinstance(json.loads(deep)["reason"], list)
    # Preflight checks the packet again, but must never walk the malformed reply.
    walk = redaction.redact_strings

    def checked_walk(value):
        if isinstance(value, dict) and "reason" in value:
            pytest.fail("malformed reply walked")
        return walk(value)

    monkeypatch.setattr(redaction, "redact_strings", checked_walk)
    hold = replay_outcome(state, intent, intent, packet, replace(settled, raw_reply=deep), already_applied=False)
    assert hold.plan.action == "hold"


def test_confirmed_validity_keeps_original_critical_fix(slate, adjudication_packet_inputs):
    subject, rows, options = adjudication_packet_inputs
    packet = project_adjudication(subject, rows, **options)
    state = replace(slate, findings=(SlateFinding("F7", ("Critical",), validity_disputed=True),))
    intent, settled = settlement_for(
        packet, {"decision": "rated", "severity": "Critical", "evidence": ["E1"], "reason": "Still mandatory."},
    )
    result = replay_outcome(state, intent, intent, packet, settled, already_applied=False)
    assert result.applied_rating == "Critical" and not result.refuted
    assert result.plan.action == "mandatory" and result.plan.required == ("F7",)


@pytest.mark.parametrize("reverse", [False, True])
def test_interacting_disputes_recompute_after_each_ruling_then_converge(
    slate, adjudication_packet_inputs, convergence_inputs, reverse,
):
    subject, rows, options = adjudication_packet_inputs
    original = replace(slate, before_target=False, approvals_verified=False, findings=(
        SlateFinding("F7", ("Medium", "Low")),
        SlateFinding("F3", ("High", "Medium"), validity_disputed=True),
        SlateFinding("F2", ("High", "Medium", "Critical")),
    ))
    if reverse:
        original = replace(original, findings=tuple(
            replace(row, ratings=row.ratings[::-1]) for row in reversed(original.findings)
        ))
    state = original
    for finding_id, verdict in (
        ("F2", {"decision": "rated", "severity": "Low"}),
        ("F3", {"decision": "refuted"}),
    ):
        plan = classify_slate(state)
        assert (plan.action, plan.dispute_id) == ("adjudicate", finding_id)
        packet = project_adjudication(subject, rows, **options)
        intent, settlement = settlement_for(packet, dict(verdict, evidence=["E1"], reason="Verified trigger."))
        outcome = replay_outcome(state, intent, intent, packet,
                                 replace(settlement, full_refutation_verified=True), already_applied=False)
        state = outcome.next_state
        assert state and state.approvals_verified is False
        assert outcome.plan == classify_slate(state)
    assert len(original.findings) == 3 and len(state.findings) == 2
    assert outcome.plan.action == "convergence" and outcome.plan.advisory == ("F2", "F7")
    objective, advisories, excerpts, options = convergence_inputs
    objective = replace(objective, stop_needs_independent_recheck=True)
    packet = project_convergence(objective, advisories, excerpts, **options)
    intent, settled = settlement_for(packet, {"decision": "stop", "ids": [], "reason": "Small benefit."})
    stop = replay_outcome(state, intent, intent, packet, settled, already_applied=False)
    assert stop.plan.action == "independent-recheck" and stop.deferred == ("F2", "F7")
    assert stop.next_state is None


def test_cap_only_asks_about_material_disputes_until_hold_is_unavoidable(slate, adjudication_packet_inputs):
    cap = replace(slate, review_slot=False, findings=(
        SlateFinding("F1", ("Low",), validity_disputed=True),
        SlateFinding("F2", ("Medium", "High")),
        SlateFinding("F3", ("High",), validity_disputed=True),
    ))
    assert classify_slate(cap).dispute_id == "F2"
    subject, rows, options = adjudication_packet_inputs
    packet = project_adjudication(subject, rows, **options)
    for rating, expected in (("Medium", "adjudicate"), ("High", "hold")):
        intent, settled = settlement_for(packet, {
            "decision": "rated", "severity": rating, "evidence": ["E1"], "reason": "Verified impact.",
        })
        result = replay_outcome(cap, intent, intent, packet, settled, already_applied=False)
        assert result.plan.action == expected
        assert result.plan.dispute_id == ("F3" if rating == "Medium" else None)
        assert not result.plan.required and not result.plan.advisory


def test_invariant_late_high_hold_does_not_mask_a_possible_critical_fix(slate):
    state = replace(slate, before_target=False, explicit_minimum="Critical", findings=(
        SlateFinding("F1", ("High",)),
        SlateFinding("F2", ("Low", "High")),
        SlateFinding("F3", ("High", "Critical")),
    ))
    assert classify_slate(state).dispute_id == "F2"
    assert classify_slate(replace(state, findings=state.findings[:2])).action == "hold"


def test_new_refutation_cannot_erase_older_high_closure(slate, adjudication_packet_inputs):
    state = replace(slate, before_target=False, explicit_minimum="Critical", findings=(
        SlateFinding("F1", ("Critical",), validity_disputed=True, prior_unclosed="High"),
    ))
    assert classify_slate(state).dispute_id == "F1"
    subject, rows, options = adjudication_packet_inputs
    packet = project_adjudication(subject, rows, **options)
    intent, settled = settlement_for(packet, {
        "decision": "refuted", "evidence": ["E1"], "reason": "New path disproved.",
    })
    result = replay_outcome(state, intent, intent, packet,
                            replace(settled, full_refutation_verified=True), already_applied=False)
    assert result.plan.action == "hold" and result.plan.blocked_required == ("F1",)
    assert not result.refuted and result.next_state.findings[0].prior_unclosed == "High"


@pytest.mark.parametrize("problem", ["late", "early", "unsettled", "denied"])
def test_fallback_uses_independent_proof_only_after_verified_rejection(slate, convergence_inputs, problem):
    subject, advisories, rows, options = convergence_inputs
    early = problem != "late"
    if early:
        subject = replace(subject, current_round=1, prior_rounds=0)
    state = replace(slate, before_target=early, findings=(
        SlateFinding("F2", ("Low",)), SlateFinding("F7", ("Low", "Medium")),
    ))
    packet = project_convergence(subject, advisories, rows, **options)
    intent = ReplayIntent("synthetic", "0" * 64, packet.digest)
    rejected = VerifiedSettlement(intent, "", "rejected", problem != "denied", problem != "unsettled", False)
    result = replay_outcome(state, intent, intent, packet, rejected, already_applied=False, proof_ready=("F7",))
    if problem == "early":
        assert result.plan.action == "advisory-fold" and result.plan.advisory == ("F7",)
        assert result.deferred == ("F2",) and result.plan.advisory_ranges == (("F7", ("Low", "Medium")),)
    elif problem == "late":
        assert result.plan.action == "check_approval" and result.deferred == ("F2", "F7")
    else:
        assert result.plan.action == "hold" and result.next_state is None


def test_projection_holds_if_either_mode_requires_redaction(adjudication_packet_inputs, convergence_inputs):
    subject, rows, options = adjudication_packet_inputs
    assert project_adjudication(replace(subject, trigger="token=fixture-secret"), rows, **options) is None
    objective, advisories, rows, options = convergence_inputs
    unsafe = replace(objective, exclusions=("password=fixture-secret",))
    assert project_convergence(unsafe, advisories, rows, **options) is None


def test_union_from_individual_joint_and_coordinator_is_exact_and_blind(adjudication_packet_inputs):
    subject, rows, options = adjudication_packet_inputs
    originals = {
        "individual": b"Critical\nOriginal read: Orchid.",
        "joint": b"Low\nPreview read: Orchid.",
        "coordinator": b"High\nOriginal read: Orchid.",
    }
    pins = {name: sha256(raw).hexdigest() for name, raw in originals.items()}
    anchors = {}
    for name, raw in originals.items():
        fact = rows[0 if name == "joint" else 1]
        anchors[name] = (EvidenceAnchor(fact.evidence_id, fact.source_order, raw.index(b"\n") + 1,
                                        len(fact.text), fact.source_excerpt_digest),)
    inventory = {"required_ids": options["required_ids"]}
    union = extract_evidence(originals, pins, anchors, **inventory)
    assert union == rows
    assert project_adjudication(subject, union, **options) == project_adjudication(subject, rows, **options)
    changed = originals | {"individual": b"Low\nOriginal read: Orchid."}
    changed_pins = pins | {"individual": sha256(changed["individual"]).hexdigest()}
    changed_anchors = anchors | {"individual": (replace(anchors["individual"][0], start=4),)}
    assert extract_evidence(changed, changed_pins, changed_anchors, **inventory) == rows
    assert extract_evidence(changed, pins, anchors, **inventory) is None
    assert extract_evidence(changed, changed_pins, anchors, **inventory) is None
    assert extract_evidence(originals, pins, anchors, required_ids=("E1",)) is None
    assert extract_evidence(originals, pins, anchors | {"joint": ()}, **inventory) is None
    assert extract_evidence(originals, pins, anchors | {"joint": anchors["individual"]}, **inventory) is None
    for missing in originals:
        cut = {name: raw for name, raw in originals.items() if name != missing}
        assert extract_evidence(cut, pins, anchors, **inventory) is None


def test_packet_preflight_rejects_extra_fields_or_drift_even_with_recomputed_digest(
    slate, convergence_inputs, adjudication_packet_inputs,
):
    subject, advisories, rows, options = convergence_inputs
    before = replace(slate, findings=(SlateFinding("F2", ("Low",)), SlateFinding("F7", ("Medium", "Low"))))
    late = replace(before, before_target=False)
    packet = project_convergence(subject, advisories, rows, **options)
    assert packet_matches(late, packet)
    assert not packet_matches(before, packet)  # wrong threshold
    assert not packet_matches(replace(late, review_slot=False), packet)
    assert not packet_matches(replace(late, findings=late.findings[:1]), packet)
    dropped = replace(late, findings=(late.findings[0], SlateFinding("F7", ("Low",))))
    assert not packet_matches(dropped, packet)
    subject, rows, options = adjudication_packet_inputs
    dispute = replace(slate, findings=(SlateFinding("F7", ("High", "Low")),))
    adjudication = project_adjudication(subject, rows, **options)
    assert packet_matches(dispute, adjudication)
    assert not packet_matches(dispute, packet)
    assert not packet_matches(late, adjudication)
    for state, original in ((late, packet), (dispute, adjudication)):
        for extra in ({"desired_verdict": "approve"}, {"evidence": []}, {"exclusions": ["token=fixture-secret"]}):
            raw = json.dumps(json.loads(original.payload) | extra, sort_keys=True, separators=(",", ":")).encode()
            altered = replace(original, payload=raw, digest=sha256(raw).hexdigest())
            assert not packet_matches(state, altered)
            intent = ReplayIntent("synthetic", "0" * 64, altered.digest)
            rejected = VerifiedSettlement(intent, "", "rejected", True, True, False)
            outcome = replay_outcome(state, intent, intent, altered, rejected, already_applied=False)
            assert outcome.plan.action == "hold"


def test_mixed_proof_loss_only_removes_linked_work(slate):
    state = replace(slate, findings=(
        SlateFinding("F1", ("High",)), SlateFinding("F2", ("Medium",)), SlateFinding("F3", ("Low",)),
        SlateFinding("F4", ("Medium", "Low")), SlateFinding("F5", ("Critical",)),
    ))
    plan = classify_slate(state)
    ready = ("F2", "F4")
    result = screen_mixed(plan, proof_ready=ready, inseparable=(("F2", "F3"),))
    assert result.action == "mandatory" and result.required == ("F1", "F5")
    assert result.advisory == ("F4",) and result.deferred == ("F2", "F3")
    assert result.advisory_ranges == (("F4", ("Low", "Medium")),)
    assert screen_mixed(plan).required == ("F1", "F5")
    blocked = screen_mixed(plan, proof_ready=ready, inseparable=(("F1", "F2"), ("F2", "F3")))
    assert blocked.action == "hold" and blocked.independent_required == ("F5",)
    assert blocked.blocked_required == ("F1",)
    assert fallback_convergence(state, proof_ready=ready).plan.action == "hold"


def test_fallback_does_not_bypass_discretionary_limits_or_create_work(slate):
    state = replace(slate, findings=(SlateFinding("F2", ("Medium",)),))
    assert fallback_convergence(state, stop_needs_independent_recheck=True).plan.action == "independent-recheck"
    assert fallback_convergence(state, proof_ready=("F2",)).plan.action == "advisory-fold"
    for change in ({"review_slot": False}, {"discretionary_progress": "unknown"}, {"preflight_verified": False},
                   {"before_target": False, "explicit_minimum": "High"}):
        assert fallback_convergence(replace(state, **change), proof_ready=("F2",)).plan.action == "hold"
    for invalid in (("F2", "F2"), ("F3",)):
        assert fallback_convergence(state, proof_ready=invalid).plan.action == "hold"
