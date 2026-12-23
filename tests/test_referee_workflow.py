"""Exercise the private Polish referee coordinator without providers or user state."""

from dataclasses import replace
import json
from types import SimpleNamespace

import pytest

from claudna import referee as policy
from claudna import referee_workflow as workflow
from claudna.session_store.continuity import canonical_scope, write_context
from claudna.session_store.review_snapshot import sha256
from claudna.session_store.store import SessionStore


def matrix():
    groups = {}
    pins = {}
    for mode, prefix in (("adjudicate", "A"), ("convergence", "C")):
        key = mode, "route"
        grades = tuple(policy.ReviewedScore(f"{prefix}{n:02}", True) for n in range(1, 13))
        group = policy.ReviewedGroup("native", "a" * 64, "b" * 64, grades)
        groups[key] = group
        pins[key] = policy.GroupPins(group.behavior_digest, policy.reviewed_group_digest(key, group))
    return pins, groups


@pytest.fixture
def round_case(tmp_path, monkeypatch):
    monkeypatch.setattr(workflow, "_installed", lambda *_: True)  # Synthetic matrix only.
    root = tmp_path.resolve()
    op = "op-9dad5fa961d14877909c4138e2032f53"
    directory = root / "operations" / op
    directory.mkdir(parents=True)
    owner, host, scope = "test-owner", "claude", "runtime:isolated"
    monkeypatch.setenv("CLAUDE_SESSION_ID", owner)
    store = SessionStore(root)
    artifacts = store.session(owner).paths.artifacts
    artifacts.mkdir(parents=True)
    write_context(store, current_sid=owner, host=host, scope=scope, privacy="private")
    snapshot = sha256(b"tested pair")
    body = b"Recovery fails for one consumer."
    original = artifacts / "review.md"
    original.write_bytes(body)
    allocation = {
        "version": 1, "scope": canonical_scope(scope), "operation": op, "slice": "1" * 64,
        "round": 1, "snapshot": snapshot, "reports": [{"name": original.name, "sha256": sha256(body)}],
    }
    pref = policy.RefereePreference(True, "default")
    wait = workflow.ReviewWait.from_receipt(**receipt_options(snapshot, body))
    member = workflow.Slice("1" * 64, pref, 2, 1, 2, None, frozenset({"route"}))
    findings = (policy.SlateFinding("F1", ("High", "Medium")),)
    state = policy.SlateState(findings, pref, True, True, True, False, None, "eligible")
    evidence = workflow.RoundEvidence(
        ("sol",), (wait,), (member,), state, (("F1", "e" * 64),), "a" * 64, "c" * 64, ("parent",),
    )
    selected = workflow.Route("route", "distinct", "f" * 64, *matrix(), identity={"host": host})
    case = SimpleNamespace(
        evidence=evidence, selected=selected, proof=(), attempts=[], recovered=[], body=body, directory=directory,
        disposition="accepted", settled={}, injected=None, manifest=allocation, original=original, state=state,
        response={"decision": "stop", "ids": [], "reason": "Limited benefit."},
        rating={"decision": "rated", "severity": "Medium", "evidence": ["E1"], "reason": "Recoverable."},
    )

    def observe(binding, reports):
        assert reports == (body,)
        return case.evidence

    def project(current, plan, originals):
        text = originals[0]
        neutral = (policy.NeutralExcerpt("E1", 0, text.decode(), sha256(text)),)
        if plan.action == "adjudicate":
            return policy.project_adjudication(
                policy.AdjudicationSubject("Recover", (), "Expired", "Recover", "Retry", "Impact"),
                neutral, required_ids=("E1",), source_coverage_verified=True,
                safe_disclosure_verified=True, max_bytes=65536,
            )
        rows = tuple(
            policy.EligibleAdvisory(
                row.finding_id, row.ratings, ("E1",), "Use existing handler", "one file", "run fixture",
            )
            for row in current.findings if row.finding_id in plan.advisory
        )
        return policy.project_convergence(
            policy.ConvergenceSubject("Recover", (), 2, 1, 0, 1, "One check",
                                      not current.approvals_verified, ()),
            rows, neutral, eligible_ids=plan.advisory, verified_closures=(), closure_ids=(),
            observed_regressions=(), regression_ids=(), snapshot_verified=True,
            eligible_slate_verified=True, safe_disclosure_verified=True, max_bytes=65536,
        )

    def dispatch(intent, assignment, route):
        assert route == case.selected
        reserved = json.loads((directory / f"referee-{intent.operation_id}.json").read_bytes())
        prompt, packet = assignment.split("\n## Evidence packet\n")
        mode = json.loads(packet)["mode"]
        assert ("## Severity rubric" in prompt) == (mode == "adjudicate")
        assert sha256(packet.encode()) == intent.packet_digest
        assert sha256(assignment.encode()) == reserved["assignment"]
        assert "REQUEST_CHANGES" not in packet and "reviewer" not in packet and "coordinator" not in packet
        case.attempts.append(mode)
        if case.injected:
            case.injected()
        return assignment, case.rating if mode == "adjudicate" else case.response

    def verify_wait(intent, completed, route):
        assignment, answer = completed
        worker = "fresh-" + str(len(case.attempts))
        value = workflow.Observation(
            policy.VerifiedSettlement(intent, json.dumps(answer), case.disposition, True, True, True, True),
            sha256(json.dumps(answer).encode()), case.proof, worker, worker, route.model, sha256(assignment.encode()),
        )
        case.settled[intent] = value
        return value

    def recover(intent, route):
        case.recovered.append(intent)
        return case.settled.get(intent)

    case.coordinator = SimpleNamespace(
        observe=observe, project=project, route=lambda *_: case.selected,
        dispatch=dispatch, verify_wait=verify_wait, recover=recover, unapplied=lambda _: True,
        proof_ready=lambda _: case.proof, inseparable=lambda _: (),
    )

    def run(owner=owner):
        if owner != "test-owner":
            monkeypatch.setenv("CLAUDE_SESSION_ID", owner)
            dest = store.session(owner).paths.artifacts
            dest.mkdir(parents=True, exist_ok=True)
            write_context(store, current_sid=owner, host=host, scope=scope, privacy="private")
            (dest / original.name).write_bytes(body)
        else:
            dest = artifacts
        manifest = dest / "round.json"
        manifest.write_text(json.dumps(case.manifest))
        return workflow.run_polish_round(
            store, owner=owner, host=host, scope=scope, manifest=manifest, digest=sha256(manifest.read_bytes()),
            coordinator=case.coordinator,
        )
    case.run = run
    return case


def test_one_round_can_ask_two_distinct_questions_without_retry(round_case):
    case = round_case
    result = case.run()
    assert result.plan.action == "independent-recheck" and not result.plan.required
    assert case.attempts == ["adjudicate", "convergence"]
    assert case.run() == result
    assert len(case.recovered) == 2
    case.coordinator.unapplied = lambda _: False
    assert case.run().plan.action == "hold"
    case.manifest["round"] += 1
    assert case.run().plan.action == "hold"
    assert len(case.attempts) == 2
    assert all(p.stat().st_mode & 0o077 == 0 for p in case.directory.glob("*.json"))


def test_each_question_needs_a_fresh_worker(round_case):
    verify = round_case.coordinator.verify_wait
    round_case.coordinator.verify_wait = lambda *args: replace(
        verify(*args), worker_id="reused", completed_wait_id="reused",
    )
    outcome = round_case.run()
    assert outcome.plan.action == "hold" and "readback only" in outcome.plan.reason
    assert len(list(round_case.directory.glob("*.decision.json"))) == 1


def test_transfer_reuses_the_original_decision_and_never_dispatches_again(round_case):
    case = round_case
    approved_advisories(case)
    result = case.run()
    assert result.plan.action == "check_approval"
    assert case.run(owner="successor") == result
    assert case.attempts == ["convergence"] and len(case.recovered) == 1


def test_corrupt_prior_intent_or_foreign_host_never_launches(round_case):
    case = round_case
    selected = case.selected
    case.selected = replace(selected, identity={"host": "codex"})
    assert case.run().plan.action == "hold"
    case.selected = selected
    (case.directory / ("referee-" + "a" * 64 + ".json")).write_text("{")
    assert case.run().plan.action == "hold"
    assert not case.attempts


@pytest.mark.parametrize("field,value", [
    ("worker_id", ""), ("completed_wait_id", "other"), ("model", "other"), ("assignment_digest", "f" * 64),
])
def test_mismatched_native_wait_cannot_supply_a_decision(round_case, field, value):
    case = round_case
    verify = case.coordinator.verify_wait
    case.coordinator.verify_wait = lambda *args: replace(verify(*args), **{field: value})
    assert case.run().plan.action == "hold"
    assert not list(case.directory.glob("*.decision.json"))
    assert case.attempts == ["adjudicate"]


def test_stale_inputs_or_incomplete_wait_never_launch(round_case):
    case = round_case
    valid = case.evidence
    for changed in (replace(valid, assignments=("sol", "joint")), replace(valid, waits=()),
                    replace(valid, waits=(replace(valid.waits[0], snapshot="d"*64),)),
                    replace(valid, facts=()), replace(valid, waits=(replace(valid.waits[0], verdict="unknown"),))):
        case.evidence = changed
        assert case.run().plan.action == "hold"
    assert not case.attempts


def test_post_wait_drift_and_missing_finish_never_retry(round_case):
    case = round_case
    case.injected = lambda: case.original.write_bytes(b"unrelated change")
    assert case.run().plan.action == "hold"
    case.original.write_bytes(case.body)
    assert case.run().plan.action == "hold"
    assert case.attempts == ["adjudicate"]
    assert not case.settled


def test_ambiguous_settlement_cannot_turn_into_fallback(round_case):
    case = round_case
    case.coordinator.verify_wait = lambda *_: None
    assert case.run().plan.action == "hold"
    assert case.run().plan.action == "hold"
    assert case.attempts == ["adjudicate"]


def test_joint_constraints_and_model_consent_are_intersections(round_case):
    case = round_case
    member, = case.evidence.slices
    joint = replace(member, identity="2"*64, allow_same_model=True)
    case.selected = replace(case.selected, model="reviewer")
    for a, b in ((member, joint), (joint, member)):
        case.evidence = replace(case.evidence, slices=(a, b))
        assert case.run().plan.action == "hold"
        case.evidence = replace(case.evidence, slices=(a, replace(b, limit=1)))
        assert case.run().plan.action == "hold"
        case.evidence = replace(case.evidence, slices=(a, replace(b, preference=policy.RefereePreference(False, "explicit"))))
        assert case.run().plan.action == "legacy"
    assert not case.attempts
    case.evidence = replace(case.evidence, slices=(replace(member, allow_same_model=True), joint))
    assert case.run().plan.action == "independent-recheck"
    assert case.attempts == ["adjudicate", "convergence"]


def test_refutation_needs_positive_proof_and_preserves_rejection(round_case):
    case = round_case
    finding = policy.SlateFinding("F1", ("High",), validity_disputed=True)
    case.evidence = replace(case.evidence, state=replace(case.state, findings=(finding,)))
    case.rating = {"decision": "refuted", "evidence": ["E1"], "reason": "Trigger proven unreachable."}
    assert case.run().plan.action == "independent-recheck"
    assert case.attempts == ["adjudicate"]


def approved_advisories(case):
    rows = (policy.SlateFinding("F1", ("Medium",)), policy.SlateFinding("F2", ("Low",)))
    case.evidence = replace(
        case.evidence, state=replace(case.state, findings=rows), facts=case.evidence.facts + (("F2", "3"*64),),
        waits=(replace(case.evidence.waits[0], verdict="APPROVE"),),
    )


def test_loss_of_recovery_proof_does_not_buy_a_review_for_a_label(round_case):
    case = round_case
    approved_advisories(case)
    case.response = {"decision": "continue", "ids": ["F1", "F2"], "benefit": "Recover", "risk": "Shared",
                     "check": "Both fixtures", "reason": "Reuse handler"}
    case.proof = ("F2",)
    assert case.run().plan.action == "check_approval"
    assert case.attempts == ["convergence"]


def test_recorded_rejection_recomputes_only_verified_fallback(round_case):
    case = round_case
    approved_advisories(case)
    case.proof = ("F1",)
    case.disposition = "rejected"
    outcome = case.run()
    assert outcome.plan.action == "advisory-fold" and outcome.plan.advisory == ("F1",)
    assert case.run() == outcome
    case.settled.clear()
    assert case.run().plan.action == "hold"
    assert case.attempts == ["convergence"]


def test_uncheckable_low_does_not_block_independent_high(round_case):
    case = round_case
    approved_advisories(case)
    rows = (policy.SlateFinding("F1", ("High",)), policy.SlateFinding("F2", ("Low",), verification_possible=False))
    case.evidence = replace(case.evidence, state=replace(case.state, findings=rows))
    plan = case.run().plan
    assert plan.action == "mandatory" and plan.required == ("F1",) and plan.deferred == ("F2",)
    assert not case.attempts


def mixed_defaults(case, severity="High"):
    scope = policy.FixScope("api#8", "team", "save/retry", ("retry",), ("api", "joint"))
    rows = (policy.SlateFinding("F1", (severity,), scope=scope),
            policy.SlateFinding("F2", ("Medium",), scope=scope, straightforward=True))
    member = replace(case.evidence.slices[0], review_target=1, inherited_defaults=True)
    case.evidence = replace(case.evidence, slices=(member,), state=replace(case.state, findings=rows),
                            facts=case.evidence.facts + (("F2", "3"*64),))
    case.proof = ("F2",)
    return rows, member


@pytest.mark.parametrize("severity", ["High", "Critical"])
def test_only_verified_mediums_share_a_required_review(round_case, severity):
    case = round_case
    (required, medium), _ = mixed_defaults(case, severity)
    rows = (required, medium, replace(medium, finding_id="F3"),
            replace(medium, finding_id="F4", ratings=("Low",)),
            replace(medium, finding_id="F5", ratings=("Medium", "Low")))
    case.evidence = replace(case.evidence, state=replace(case.state, findings=rows),
                            facts=tuple((row.finding_id, sha256(row.finding_id.encode())) for row in rows))
    case.proof = ("F2", "F3")
    outcome = case.run()
    assert outcome.plan.action == "mandatory" and outcome.plan.required == ("F1",)
    assert outcome.plan.advisory == ("F2", "F3") and outcome.deferred == ("F4", "F5")
    case.proof = ("F2",)
    assert case.run().plan.deferred == ("F3", "F4", "F5")
    case.coordinator.inseparable = lambda _: (("F1", "F3"),)
    assert case.run().plan.action == "hold"
    assert not case.attempts


@pytest.mark.parametrize("change", [
    {"pr": "web#8"}, {"owner": "others"}, {"code_path": "save/header"},
    {"checks": ("retry", "browser")}, {"reviewers": ("api", "joint", "web")},
    {"checks": ()}, {"reviewers": ("",)}, {"code_path": " "},
])
def test_extra_or_unknown_coverage_defers_medium(round_case, change):
    case = round_case
    (required, medium), _ = mixed_defaults(case)
    rows = required, replace(medium, scope=replace(medium.scope, **change))
    case.evidence = replace(case.evidence, state=replace(case.state, findings=rows))
    case.proof = ()
    plan = case.run().plan
    assert plan.required == ("F1",) and plan.deferred == ("F2",)


@pytest.mark.parametrize("change", [
    {"scope": None}, {"straightforward": False}, {"straightforward": 1},
    {"verification_possible": False}, {"unchanged_failed_remedy": True},
])
def test_unproven_medium_does_not_block_required_work(round_case, change):
    case = round_case
    (required, medium), _ = mixed_defaults(case)
    rows = required, replace(medium, **change)
    case.evidence = replace(case.evidence, state=replace(case.state, findings=rows))
    case.proof = ()
    plan = case.run().plan
    assert plan.required == ("F1",) and plan.deferred == ("F2",)


@pytest.mark.parametrize("change", [
    {"inherited_defaults": False}, {"explicit_minimum": "High"}, {"used": 2, "limit": 3},
])
def test_every_slice_must_be_on_its_first_inherited_round(round_case, change):
    case = round_case
    _, member = mixed_defaults(case)
    other = replace(member, identity="9"*64, **change)
    # The caller's state cannot override verified per-slice provenance.
    state = replace(case.evidence.state, first_round_defaults=True)
    case.evidence = replace(case.evidence, slices=(member, other), state=state)
    case.proof = ()
    plan = case.run().plan
    assert plan.required == ("F1",) and plan.deferred == ("F2",)


def test_inherited_defaults_still_respect_cap_and_saved_target(round_case):
    case = round_case
    _, member = mixed_defaults(case)
    case.evidence = replace(case.evidence, slices=(replace(member, limit=1),))
    assert case.run().plan.action == "hold"
    case.evidence = replace(case.evidence, slices=(replace(member, review_target=2, inherited_defaults=False),))
    assert case.run().plan.advisory == ("F2",)


def test_offline_mixed_selection_requires_provenance_and_one_complete_scope(round_case):
    from dataclasses import asdict

    case = round_case
    (high, medium), _ = mixed_defaults(case)
    other = replace(high, finding_id="F3", scope=replace(high.scope, checks=("extra",)))
    medium = replace(medium, scope=replace(medium.scope, checks=("retry", "extra")))
    state = asdict(replace(case.state, before_target=False, findings=(high, medium, other)))
    del state["approvals_verified"]
    state["verdicts"] = ["REQUEST_CHANGES"]

    def classify():
        request = json.loads(json.dumps({"op": "classify", "state": state}))
        return policy._policy_request(request)["policy"]

    state["first_round_defaults"] = True
    assert classify()["deferred"] == ("F2",)  # Two different fixes cannot pool checks.
    state["findings"][0]["scope"]["checks"] = ["retry", "extra"]
    assert classify()["advisory"] == ("F2",)
    del state["first_round_defaults"]
    assert classify()["deferred"] == ("F2",)


@pytest.mark.parametrize("allowed,expected", [(True, "independent-recheck"), (False, "hold")])
def test_default_unsubmitted_rejection_can_only_recheck_once(round_case, allowed, expected):
    case = round_case
    case.selected = None
    finding = policy.SlateFinding("F1", ("Low",))
    member = replace(case.evidence.slices[0], review_target=1, verdict_recheck_allowed=allowed)
    case.evidence = replace(case.evidence, state=replace(case.state, findings=(finding,)), slices=(member,))
    outcome = case.run()
    assert outcome.plan.action == expected and not case.attempts
    decision, = case.directory.glob("*.decision.json")
    assert json.loads(decision.read_bytes())["action"] == expected
    assert outcome.deferred == ("F1",)
    if allowed:
        case.manifest["round"] = 2
        case.evidence = replace(case.evidence, slices=(replace(member, used=2),),
                                rechecked=True, recheck_of=sha256(decision.read_bytes()))
        assert case.run().plan.action == "hold"
        wait = workflow.ReviewWait.from_receipt(**receipt_options(
            case.manifest["snapshot"], case.body, verdict="APPROVE", worker="new", wait=b"fresh wait",
        ))
        case.evidence = replace(case.evidence, waits=(wait,))
        assert case.run().plan.action == "check_approval" and not case.attempts


def test_joint_closure_needs_matching_results_for_both_consumers():
    a, b = ("F1", "consumer1"), ("F1", "consumer2")
    checks = {a: "a"*64, b: "b"*64}
    pins = {"consumer1": "c"*64, "consumer2": "d"*64}
    outcomes = {a: (pins[a[1]], checks[a], True)}
    assert workflow.verified_closures(checks, outcomes, pins) == ()
    outcomes[b] = (pins[b[1]], checks[a], True)
    assert workflow.verified_closures(checks, outcomes, pins) == ()
    outcomes[b] = (pins[b[1]], checks[b], True)
    assert workflow.verified_closures(checks, outcomes, pins) == ("F1",)


@pytest.mark.parametrize("mode", ["adjudicate", "convergence"])
def test_private_policy_helper_rebuilds_anchored_input_without_dispatch_or_authority(round_case, tmp_path, mode):
    from dataclasses import asdict
    import subprocess
    import sys

    case = round_case
    if mode == "convergence":
        approved_advisories(case)
    state = asdict(case.evidence.state)
    del state["approvals_verified"]
    state["verdicts"] = [case.evidence.waits[0].verdict]
    fact = policy.NeutralExcerpt("E1", 0, case.body.decode(), sha256(case.body))
    projection = dict(excerpts=[asdict(fact)], required_ids=["E1"])
    if mode == "adjudicate":
        subject = policy.AdjudicationSubject("Recover", (), "Expired", "Recover", "Retry", "Impact")
        projection.update(subject=asdict(subject), finding_id="F1")
        reply = case.rating
    else:
        subject = policy.ConvergenceSubject("Recover", (), 2, 1, 0, 1, "One check", False, ())
        rows = [asdict(policy.EligibleAdvisory(row.finding_id, row.ratings, ("E1",), "Reuse", "one file", "test"))
                for row in case.evidence.state.findings]
        projection.update(subject=asdict(subject), advisories=rows, closures=[], regressions=[])
        reply = dict(decision="continue", ids=["F1"], benefit="Consistent retry", risk="Regression",
                     check="Run test", reason="Verify recovery")
        state["proof_ready"] = ["F1"]
    request = {"op": "classify", "state": dict(state, projection=projection)}

    def invoke(value, error=False):
        argv = [sys.executable, "-B", "-I", "-S", str(policy.__file__)]
        raw = value if isinstance(value, str) else json.dumps(value)
        child = subprocess.run(argv, cwd=tmp_path, input=raw, text=True, capture_output=True)
        assert child.returncode == (2 if error else 0), child.stdout
        result = json.loads(child.stdout)
        if error:
            assert result == {"error": "invalid policy input"}
        return result

    (tmp_path / "redact.py").write_text("raise RuntimeError('project redactor executed')\n")
    initial = invoke(request)
    assert initial["policy"]["action"] == mode
    prompt, packet = initial["assignment"].split("\n## Evidence packet\n")
    assert ("## Severity rubric" in prompt) == (mode == "adjudicate")
    assert json.loads(packet)["evidence"] == [{"id": "E1", "excerpt": case.body.decode()}]
    assert "verdicts" not in packet
    assert sha256(initial["assignment"].encode()) == initial["assignment_sha256"]
    apply = dict(request, op="apply", assignment_sha256=initial["assignment_sha256"], reply=reply)
    result = invoke(apply)
    if mode == "adjudicate":
        assert result["rating"] == "Medium" and result["policy"]["action"] == "convergence"
        refute = dict(apply, reply=dict(decision="refuted", evidence=["E1"], reason="No trigger"))
        assert invoke(refute)["policy"]["action"] == "hold"
        masked = dict(apply, reply=dict(reply, reason="[REDACTED]"))
        assert invoke(masked)["policy"]["action"] == "hold"
    else:
        assert result["policy"]["action"] == "advisory-fold" and result["policy"]["advisory"] == ["F1"]
    for bad in (dict(request, qualified=True), dict(apply, assignment_sha256="a"*64),
                dict(request, state=dict(request["state"], approvals_verified=True)),
                '{"findings":[],"findings":[]}', "x"*65537):
        invoke(bad, error=True)
    projection["excerpts"][0]["text"] = "changed"
    invoke(apply, error=True)
    assert not list(tmp_path.glob("*.pyc"))


def receipt_options(snapshot, report, *, assignment="sol", host="codex", worker="original",
                    wait=b"completed wait", verdict="REQUEST_CHANGES"):
    plan = "c" * 64
    acceptance = json.dumps({
        "format": 1, "host": host, "base": "base", "snapshot_sha256": snapshot,
        "reviewer_snapshot_sha256": snapshot, "plan_sha256": plan, "reviewer_plan_sha256": plan,
        "review_verdict": verdict, "assignment": assignment, "reviewer_model": "reviewer",
        "spawn_id": worker, "completed_wait_id": worker, "verdict": "accepted",
        "completed_wait_sha256": sha256(wait), "report_sha256": sha256(report), "role_sha256": "a"*64,
        "findings": [], "verification_limits": [],
    }).encode()
    return dict(acceptance=acceptance, acceptance_digest=sha256(acceptance), assignment=assignment, model="reviewer",
                wait=wait, report=report, snapshot=snapshot, plan=plan, base="base", verdict=verdict)


def test_assigned_receipt_binds_wait_and_report_separately_from_approval():
    opts = receipt_options("b"*64, b"first verdict", assignment="joint")
    assert workflow.ReviewWait.from_receipt(**opts).verdict == "REQUEST_CHANGES"
    for substitution in ({"report": b"later"}, {"wait": b"other"}, {"verdict": "APPROVE"}, {"assignment": "solo"}):
        with pytest.raises(ValueError):
            workflow.ReviewWait.from_receipt(**(opts | substitution))


@pytest.mark.parametrize("second, independent", [
    ({}, False),
    ({"worker": "other"}, False),
    ({"wait": b"reissued wait"}, False),
    ({"host": "claude", "wait": b"independent wait"}, True),
])
def test_joint_assignments_require_distinct_workers_and_completions(round_case, second, independent):
    case = round_case
    first, = case.evidence.waits
    joint = workflow.ReviewWait.from_receipt(**receipt_options(
        first.snapshot, case.body, assignment="joint", **second,
    ))
    assert first.receipt != joint.receipt
    member, = case.evidence.slices
    binding = SimpleNamespace(snapshot_digest=first.snapshot, slice_id=member.identity, round_number=member.used,
                              report_pins=(("solo", first.report), ("joint", joint.report)))
    evidence = replace(case.evidence, assignments=("sol", "joint"), waits=(first, joint))
    if independent:
        # Worker names are local to a host. Identical reports can be legitimate.
        assert not workflow.joint_state(evidence, binding).approvals_verified
    else:
        with pytest.raises(ValueError, match="independent review"):
            workflow.joint_state(evidence, binding)


def test_unchanged_rejection_never_reopens_work(round_case):
    case = round_case
    case.evidence = replace(case.evidence, rechecked=True)
    assert case.run().plan.action == "hold"
    assert not case.attempts


def test_accepted_answer_survives_interruption_before_decision_record(round_case, monkeypatch):
    case = round_case
    original = workflow._record

    def interrupt(path, record):
        if path.name.endswith(".decision.json"):
            raise OSError("lost after independent settlement")
        original(path, record)

    monkeypatch.setattr(workflow, "_record", interrupt)
    assert case.run().plan.action == "hold"
    monkeypatch.setattr(workflow, "_record", original)
    assert case.run().plan.action == "independent-recheck"
    assert case.attempts == ["adjudicate", "convergence"]
    assert len(case.recovered) == 1


def test_unqualified_or_exhausted_route_never_launches(round_case):
    case = round_case
    case.selected = None
    assert case.run().plan.action == "hold"
    approved_advisories(case)
    case.proof = ("F1",)
    assert case.run().plan.advisory == ("F1",)
    member, = case.evidence.slices
    case.evidence = replace(case.evidence, slices=(replace(member, limit=member.used),))
    assert case.run().plan.action == "check_approval"
    assert not case.attempts


@pytest.mark.parametrize("drift", ["slice", "round"])
def test_foreign_slice_or_stale_counter_cannot_spend_a_round(round_case, drift):
    case = round_case
    case.manifest[drift] = "2"*64 if drift == "slice" else 2
    assert case.run().plan.action == "hold"
    assert not case.attempts


def test_interrupted_job_precedes_opt_out_or_a_new_slate(round_case):
    case = round_case
    case.coordinator.verify_wait = lambda *_: None
    assert case.run().plan.action == "hold"
    approved_advisories(case)
    assert case.run().plan.action == "hold"
    member, = case.evidence.slices
    disabled = replace(member, preference=policy.RefereePreference(False, "explicit"))
    case.evidence = replace(case.evidence, slices=(disabled,))
    assert case.run().plan.action == "hold"
    assert case.attempts == ["adjudicate"]


@pytest.mark.parametrize("disposition", ["rejected", "not-submitted", "accepted"])
def test_never_fold_half_an_inseparable_pair(round_case, disposition):
    case = round_case
    approved_advisories(case)
    case.proof = ("F1",)
    case.response = dict(decision="continue", ids=["F1"], benefit="Improve recovery", risk="Shared code",
                         check="Run test", reason="Actionable")
    case.coordinator.inseparable = lambda _: (("F1", "F2"),)
    if disposition == "not-submitted":
        case.selected = None
        case.coordinator.project = lambda *_: pytest.fail("must intersect routes before projection")
    else:
        case.disposition = disposition
    outcome = case.run()
    assert outcome.plan.action == "check_approval"
    assert outcome.deferred == ("F1", "F2")
    assert case.attempts == ([] if disposition == "not-submitted" else ["convergence"])


def test_rewording_remedy_never_mints_a_second_question(round_case):
    case = round_case
    approved_advisories(case)
    assert case.run().plan.action == "check_approval"
    project = case.coordinator.project

    def reword(*args):
        original = project(*args)
        return replace(original, payload=original.payload.replace(b"Use existing handler", b"Reuse handler"))

    case.coordinator.project = reword
    assert case.run().plan.action == "hold"
    assert case.attempts == ["convergence"]


@pytest.mark.parametrize("limit,minimum", [(3, None), (2, None), (3, "High")])
@pytest.mark.parametrize("legacy", [False, True])
def test_independent_approval_retains_the_pinned_no_fold_decision(round_case, legacy, limit, minimum):
    case = round_case
    approved_advisories(case)
    approval, = case.evidence.waits
    member = replace(case.evidence.slices[0], limit=limit, explicit_minimum=minimum)
    case.evidence = replace(case.evidence, waits=(replace(approval, verdict="REQUEST_CHANGES"),), slices=(member,))
    assert case.run().plan.action == "independent-recheck"
    decision = next(case.directory.glob("*.decision.json"))
    case.manifest["round"] = 2
    fresh = workflow.ReviewWait.from_receipt(**receipt_options(
        approval.snapshot, case.body, verdict="APPROVE", worker="new", wait=b"fresh wait",
    ))
    case.evidence = replace(case.evidence, waits=(fresh,), slices=(replace(member, used=2),),
                            rechecked=True, recheck_of=sha256(decision.read_bytes()))
    if legacy:
        path = decision.with_suffix("").with_suffix(".json")
        reservation = json.loads(path.read_bytes())
        reservation["waits"] = [approval.receipt]
        path.write_text(json.dumps(reservation))
        assert case.run().plan.action == "hold"
        assert case.attempts == ["convergence"]
        return
    assert case.run().plan.action == "check_approval"
    case.settled.clear()
    assert case.run().plan.action == "hold"
    assert case.attempts == ["convergence"]


@pytest.mark.parametrize("verdict,expected", [("REQUEST_CHANGES", "hold"), ("APPROVE", "check_approval")])
def test_no_recheck_without_a_referee_decision(round_case, verdict, expected):
    case = round_case
    finding = policy.SlateFinding("F1", ("Medium",), verification_possible=False)
    wait, = case.evidence.waits
    case.evidence = replace(case.evidence, state=replace(case.state, findings=(finding,)),
                            waits=(replace(wait, verdict=verdict),))
    assert case.run().plan.action == expected
    assert not case.attempts


def test_verdict_recheck_needs_the_final_ruling_even_without_advisories(round_case):
    case = round_case
    finding = policy.SlateFinding("F1", ("High",), validity_disputed=True)
    case.evidence = replace(case.evidence, state=replace(case.state, findings=(finding,)))
    case.rating = {"decision": "refuted", "evidence": ["E1"], "reason": "Trigger proven unreachable."}
    assert case.run().plan.action == "independent-recheck"
    decision, = case.directory.glob("*.decision.json")
    wait = workflow.ReviewWait.from_receipt(**receipt_options(
        case.manifest["snapshot"], case.body, verdict="APPROVE", worker="new", wait=b"fresh wait",
    ))
    case.manifest["round"] = 2
    member, = case.evidence.slices
    case.evidence = replace(case.evidence, waits=(wait,), slices=(replace(member, used=2),),
                            rechecked=True, recheck_of="0" * 64)
    assert case.run().plan.action == "hold"
    case.evidence = replace(case.evidence, recheck_of=sha256(decision.read_bytes()))
    assert case.run().plan.action == "check_approval"
    case.evidence = replace(case.evidence, state=replace(case.state, findings=()), facts=())
    assert case.run().plan.action == "hold"
    assert case.attempts == ["adjudicate"]


def test_recheck_after_high_downgrade_reuses_both_rulings_without_another_call(round_case):
    case = round_case
    member, = case.evidence.slices
    case.evidence = replace(case.evidence, slices=(replace(member, limit=3),))
    assert case.run().plan.action == "independent-recheck"
    decision, = [path for path in case.directory.glob("*.decision.json")
                 if json.loads(path.read_bytes())["action"] == "independent-recheck"]
    wait = workflow.ReviewWait.from_receipt(**receipt_options(
        case.manifest["snapshot"], case.body, verdict="APPROVE", worker="new", wait=b"fresh wait",
    ))
    case.evidence = replace(case.evidence, waits=(wait,), rechecked=True, recheck_of=sha256(decision.read_bytes()))
    assert case.run().plan.action == "hold"  # No slot charged yet.
    case.manifest["round"] = 2
    case.evidence = replace(case.evidence, slices=(replace(member, used=2, limit=3),))
    assert case.run().plan.action == "check_approval"
    case.evidence = replace(case.evidence, facts=(("F1", "f"*64),))
    assert case.run().plan.action == "hold"
    assert case.attempts == ["adjudicate", "convergence"]


@pytest.mark.parametrize("limit,minimum", [(3, None), (2, None), (3, "High")])
@pytest.mark.parametrize("advisory_only", [True, False])
@pytest.mark.parametrize("reissued", [{}, {"worker": "other"}, {"wait": b"reissued wait"}])
def test_reissued_acceptance_cannot_clear_a_rejection(round_case, advisory_only, reissued, limit, minimum):
    case = round_case
    original, = case.evidence.waits
    if advisory_only:
        approved_advisories(case)
    member = replace(case.evidence.slices[0], limit=limit, explicit_minimum=minimum)
    case.evidence = replace(case.evidence, waits=(original,), slices=(member,))
    assert case.run().plan.action == "independent-recheck"
    attempts = case.attempts.copy()
    decision, = [path for path in case.directory.glob("*.decision.json")
                 if json.loads(path.read_bytes())["action"] == "independent-recheck"]
    approval = workflow.ReviewWait.from_receipt(**receipt_options(
        original.snapshot, case.body, verdict="APPROVE", **reissued,
    ))
    assert approval.receipt != original.receipt
    case.manifest["round"] = 2
    case.evidence = replace(case.evidence, waits=(approval,), slices=(replace(member, used=2),),
                            rechecked=True, recheck_of=sha256(decision.read_bytes()))
    assert case.run().plan.action == "hold"
    assert case.attempts == attempts


@pytest.mark.parametrize("replacement,expected", [
    (None, "check_approval"),
    ({"worker": "new-joint", "wait": b"another fresh wait"}, "check_approval"),
    ({"worker": "original", "wait": b"reissued"}, "hold"),
    ({"worker": "other", "wait": b"completed wait"}, "hold"),
])
def test_mixed_recheck_cannot_reassign_prior_completion(round_case, replacement, expected):
    case = round_case
    original, = case.evidence.waits
    approved_advisories(case)
    member = replace(case.evidence.slices[0], limit=3)

    def approval(assignment, **identity):
        return workflow.ReviewWait.from_receipt(**receipt_options(
            original.snapshot, case.body, assignment=assignment, verdict="APPROVE", **identity,
        ))

    joint = approval("joint", worker="joint-worker", wait=b"joint completion")
    case.original.with_name("joint.md").write_bytes(case.body)
    case.manifest["reports"].append({"name": "joint.md", "sha256": joint.report})
    case.coordinator.observe = lambda *_: case.evidence
    case.evidence = replace(case.evidence, assignments=("sol", "joint"), waits=(original, joint), slices=(member,))
    assert case.run().plan.action == "independent-recheck"
    decision, = case.directory.glob("*.decision.json")
    case.manifest["round"] = 2
    fresh = approval("sol", worker="fresh", wait=b"new sol completion")
    if replacement:
        joint = approval("joint", **replacement)
    case.evidence = replace(case.evidence, waits=(fresh, joint), slices=(replace(member, used=2),),
                            rechecked=True, recheck_of=sha256(decision.read_bytes()))
    assert case.run().plan.action == expected
    assert case.attempts == ["convergence"]


def test_installed_inert_package_cannot_be_activated_by_supplied_scores():
    identity = {"model": "distinct", "capabilities_sha256": "f"*64}
    route = workflow.Route("route", "distinct", "f"*64, *matrix(), identity, "b"*64)
    assert not workflow._installed("adjudicate", route)
