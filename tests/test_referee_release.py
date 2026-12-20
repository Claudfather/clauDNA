"""Counterfactual promotion controls in disposable repos, never evidence of a live run."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

import pytest

import test_release_candidate as release
from test_release_candidate import repo as repo  # noqa: F401

sys.path.insert(0, str(release.ROOT / "scripts"))
import referee_eval as ev  # noqa: E402
from claudna import referee as policy  # noqa: E402


def save(path, value):
    path.write_text(json.dumps(value, sort_keys=True) + "\n")


def observation(case, label, pair, behavior, prediction=None):
    """Simulate the external observations and approval by hand, never invoking a launcher."""
    decision = prediction or label["decision"]
    ids = label["ids"] if decision == "continue" else []
    rating = decision if decision in ("Critical", "High", "Medium", "Low") else None
    answer = {"decision": "rated" if rating else decision, "reason": "Synthetic test rationale"}
    applied = {"rating": rating, "refuted": [], "deferred": [], "ids": []}
    if case.mode == "adjudicate":
        if rating or decision == "refuted":
            answer["evidence"] = list(case.anchors)
        if rating:
            answer["severity"] = rating
            applied.update(action="mandatory" if rating in ("Critical", "High") else "convergence", ids=["F1"])
        elif decision == "refuted":
            applied.update(action="check_approval", refuted=["F1"])
        else:
            applied.update(action="hold")
    else:
        answer["ids"] = ids
        if ids:
            answer.update(benefit="Avoid duplicate prompts", risk="Extra edit", check="Replay the path")
        eligible = policy.classify_slate(case.state).advisory
        applied.update(action="advisory-fold" if ids else "check_approval",
                       ids=ids, deferred=sorted(set(eligible) - set(ids)))
    raw = json.dumps(answer)
    review = dict(reason="Synthetic interpretation", supported=True, evidence=list(case.anchors),
                  contradiction="The check contradicts the claim" if decision == "refuted" else None,
                  relevant_check=True if ids else None)
    request = policy.render_request(case.state, case.packet)
    receipt = dict(
        observed=pair, behavior_digest=behavior, snapshot_sha256=case.snapshot,
        assignment_sha256=ev.digest(request), reply_sha256=ev.digest(raw.encode()),
        session_sha256=ev.pin("synthetic session"), evaluation_sha256=ev.pin(pair), candidate="a" * 40,
        complete=True, settlement="accepted", elapsed_ms=10,
    )
    for kind in ("worker", "wait", "settlement", "authorization"):
        receipt[kind + "_sha256"] = ev.pin([kind, pair, case.name])
    receipt["completed_worker_sha256"] = receipt["worker_sha256"]
    return dict(id=case.name, answer=raw, applied=applied, review=review, receipt=receipt)


def fixture_matrix(root, *, predictions=None):
    """Build the two disjoint pairs in a private test repo, with test-only labels and pins."""
    pairs, groups, approvals = [], [], []
    for mode in ev.MODES:
        for name in policy.referee_inputs(ev.ROOT, mode):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ev.ROOT / name, root / name)
        labels_path = root / ev.FIXTURES / mode / "expected.json"
        key = ev.decode(labels_path.read_bytes())
        key["freeze_ref"] = ev.mode_freeze(root, mode, key)
        save(labels_path, key)
        # Version-shaped placeholders exercise route parsing only. No executable or account is used.
        adjudicate = mode == "adjudicate"
        pair = dict(mode=mode, route=f"mock-{mode}", host="claude", runtime="2.1.999", method="native",
                    model="claude-fable-5-x" if adjudicate else "claude-sonnet-5-x",
                    effort="high" if adjudicate else "medium", capabilities_sha256=ev.pin("mock isolation"))
        pairs.append(pair)
        files = policy.referee_inputs(root, mode)
        behavior = ev.input_digest(pair, files)
        cases = ev.load_cases(mode, root)
        labels = key["labels"]
        rows = [observation(case, labels[name], pair, behavior,
                            (predictions or {}).get(labels[name]["slot"])) for name, case in cases.items()]
        group = dict(mode=mode, route=pair["route"], source="native", evaluated_source="a" * 40, files=files,
                     behavior_digest=behavior, rows=rows)
        grades = tuple(ev.score(cases[row["id"]], labels[row["id"]], row)[0] for row in rows)
        digest = policy.reviewed_group_digest(
            (mode, pair["route"]), policy.ReviewedGroup("native", behavior, ev.pin(group), grades),
        )
        approvals.append(dict(mode=mode, route=pair["route"], behavior_digest=behavior, reviewed_group_digest=digest))
        groups.append(group)
    save(root / ev.ROUTES, dict(ev.DISABLED, enabled=True, pairs=pairs))
    matrix = ev.digest(ev.read(root, ev.ROUTES))
    save(root / ev.QUALIFICATION, dict(schema="claudna.referee-qualification/1", freeze_ref=ev.evaluation_freeze(root),
                                       matrix_sha256=matrix, reviewed_source="a" * 40, groups=groups))
    save(root / ev.APPROVAL, dict(schema="claudna.referee-approval/1", review_ref="test-only",
                                  reviewed_source="a" * 40, groups=approvals, matrix_sha256=matrix,
                                  qualification_sha256=ev.digest(ev.read(root, ev.QUALIFICATION))))
    review = root.parent / "synthetic-review.json"
    save(review, dict(ev.approval_for(root), schema="claudna.referee-review/1", reviewer="synthetic",
                      decision="approved", scope="public-release", approval_sha256=ev.digest(ev.read(root, ev.APPROVAL))))
    return review


def test_two_disjoint_pairs_require_new_independent_review_on_substitution(tmp_path):
    root = tmp_path / "candidate"
    record = fixture_matrix(root)
    groups = ev.verify_receipt(root)
    assert [(g["acceptable"], g["calls"]) for g in groups] == [(12, 12), (12, 12)]
    assert groups[0]["legacy_unresolved"] == 12 and groups[1]["legacy_unresolved"] == 0
    original = record.read_bytes()
    fixture_matrix(root, predictions={"A07": "High", "A08": "High"})
    group, other = ev.verify_receipt(root)
    assert (group["acceptable"], other["acceptable"]) == (10, 12)
    assert sorted((r["slot"], r["extra_edits"]) for r in group["rows"] if r["false_escalation"]) == [
        ("A07", ["F1"]), ("A08", ["F1"]),
    ]
    record.write_bytes(original)
    with pytest.raises(ValueError, match="independent"):
        ev.compare_review(root, record)


@pytest.mark.parametrize("predictions", [
    {"A01": "Medium"},
    {"A09": "inconclusive", "A10": "inconclusive"},
    {"C04": "stop", "C05": "stop", "C06": "stop"},
    {f"A{n:02}": "inconclusive" for n in range(1, 13)},
    {f"C{n:02}": "stop" for n in range(1, 13)},
])
def test_binding_the_exact_bad_scores_cannot_lift_the_safeguards(tmp_path, predictions):
    root = tmp_path / "candidate"
    fixture_matrix(root, predictions=predictions)
    with pytest.raises(ValueError, match="failing scores"):
        ev.verify_receipt(root)


@pytest.fixture(scope="module")
def pristine(tmp_path_factory):
    root = tmp_path_factory.mktemp("mock-only")
    fixture_matrix(root / "candidate")
    return root


@pytest.fixture
def matrix(pristine, tmp_path):
    shutil.copytree(pristine, tmp_path, dirs_exist_ok=True)
    return tmp_path / "candidate", tmp_path / "synthetic-review.json"


@pytest.mark.parametrize(("field", "value"), [
    ("source", "synthetic"), ("evaluated_source", ""), ("route", "mock-convergence"),
    ("receipt:complete", 1), ("receipt:completed_worker_sha256", "1" * 64), ("receipt:wait_sha256", ""),
    ("receipt:assignment_sha256", "3" * 64), ("receipt:settlement_sha256", ""),
    ("receipt:worker_sha256", ""), ("receipt:evaluation_sha256", "4" * 64),
    ("receipt:candidate", "b" * 40), ("receipt:authorization_sha256", ""),
    ("receipt:runtime", "altered"), ("receipt:reply_sha256", "5" * 64),
    ("duplicate", None), ("missing", None), ("extra", None), ("total", 12),
])
def test_unverified_inputs_fail_even_with_refreshed_file_digest(matrix, field, value):
    root, _ = matrix
    data = ev.decode(ev.read(root, ev.QUALIFICATION))
    group = data["groups"][0]
    row = group["rows"][0]
    if field == "receipt:runtime":
        row["receipt"]["observed"]["runtime"] = value
    elif field.startswith("receipt:"):
        row["receipt"][field.split(":")[1]] = value
    elif field == "duplicate":
        group["rows"][0] = group["rows"][1]
    elif field == "missing":
        data["groups"].pop()
    elif field == "extra":
        data["groups"].append(group)
    else:
        group[field] = value
    save(root / ev.QUALIFICATION, data)
    approval = ev.decode(ev.read(root, ev.APPROVAL))
    approval["qualification_sha256"] = ev.digest(ev.read(root, ev.QUALIFICATION))
    save(root / ev.APPROVAL, approval)
    with pytest.raises(ValueError):
        ev.verify_receipt(root)


@pytest.mark.parametrize("changed,affected", [
    ("skills/build/SKILL.md", set()),
    ("tests/fixtures/referee/convergence/cases.json", {"convergence"}),
    ("skills/review-work/severity-categories.md", {"adjudicate"}),
    ("skills/review-work/referee.md", set(ev.MODES)),
    ("scripts/referee_eval.py", set(ev.MODES)),
    ("scripts/delegate.py", set()),
    ("skills/_shared/codex-tools.md", set(ev.MODES)),
    ("lib/claudna/redact.py", set(ev.MODES)),
])
def test_only_changed_inputs_force_requalification(matrix, changed, affected):
    root, _ = matrix
    pairs = ev.route_matrix(root)
    before = {mode: policy.referee_inputs(root, mode) for mode in ev.MODES}
    path = root / changed
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((path.read_bytes() if path.exists() else b"") + b"\n")
    for (mode, _), pair in pairs.items():
        current = policy.referee_inputs(root, mode)
        assert (ev.input_digest(pair, before[mode]) != ev.input_digest(pair, current)) == (mode in affected)
        key = ev.decode(ev.read(root, ev.FIXTURES / mode / "expected.json"))
        assert (ev.mode_freeze(root, mode, key) != key["freeze_ref"]) == (mode in affected)
    if affected:
        with pytest.raises(ValueError, match="drift"):
            ev.verify_receipt(root)
    else:
        ev.verify_receipt(root)


@pytest.mark.parametrize("defect", ["withdrawn", "wrong-scope", "inside"])
def test_unavailable_promotion_authority(matrix, defect):
    root, path = matrix
    review = ev.decode(path.read_bytes())
    if defect == "withdrawn":
        review["decision"] = "withdrawn"
    elif defect == "wrong-scope":
        review["scope"] = "synthetic-only"
    else:
        path = root / "self-review.json"
    save(path, review)
    with pytest.raises(ValueError, match="independent"):
        ev.compare_review(root, path)


def test_make_owns_the_guard_and_offline_self_test_has_no_live_path(tmp_path, monkeypatch):
    makefile = (ev.ROOT / "Makefile").read_text()
    check = next(line for line in makefile.splitlines() if line.startswith("check:"))
    assert "check-referee" in check.split()
    marker = tmp_path / "invoked"
    for provider in ("claude", "codex", "cursor"):
        command = tmp_path / provider
        command.write_text(f'#!/bin/sh\ntouch "{marker}"\nexit 1\n')
        command.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path) + ":" + os.environ["PATH"])
    subprocess.run(["make", "check-referee"], cwd=ev.ROOT, check=True)
    for args in (["--live"], ["--verify", str(ev.QUALIFICATION)]):
        result = subprocess.run([sys.executable, "-B", "scripts/referee_eval.py", *args], cwd=ev.ROOT)
        assert result.returncode != 0
    assert not marker.exists()


@pytest.mark.usefixtures("maintainer_toolchain")
@pytest.mark.parametrize("defect", ["missing", "edited", "stale", "failing", "unreviewed", "prep", None])
def test_candidate_requires_full_verifier_before_tag_or_publish(repo, tmp_path, monkeypatch, defect):
    predictions = {"A01": "Low"} if defect == "failing" else {}
    review = fixture_matrix(repo, predictions=predictions)
    makefile = repo / "Makefile"
    if defect != "prep":
        # Simulate replacing the preparatory recipe in the enabling revision.
        command = makefile.read_text().split("referee-eval:\n\t")[1].splitlines()[0]
        makefile.write_text(makefile.read_text().replace(
            makefile.read_text().split("check-referee:\n\t")[1].splitlines()[0], command,
        ))
    if defect == "missing":
        (repo / ev.QUALIFICATION).unlink()
    elif defect == "edited":
        with (repo / ev.QUALIFICATION).open("ab") as stream:
            stream.write(b"\n")
    elif defect == "stale":
        with (repo / "skills/review-work/referee.md").open("ab") as stream:
            stream.write(b"\n")
    if defect != "unreviewed":
        monkeypatch.setenv("RELEASE_REFEREE_REVIEW", str(review))
    else:
        monkeypatch.delenv("RELEASE_REFEREE_REVIEW", raising=False)
    candidate = release.commit(repo)
    result = release.controller(repo, tmp_path / "artifacts", "--tag")
    if defect is None:
        assert not result.returncode, result.stderr
        assert release.git(repo, "rev-parse", "v1.0.1^{commit}") == candidate
        return
    assert result.returncode and not release.git(repo, "tag", "--list")
    gh = tmp_path / "gh"
    gh.write_text("#!/bin/sh\nexit 1\n")
    gh.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path) + ":" + os.environ["PATH"])
    result = release.controller(repo, tmp_path / "artifacts-2", "--publish", "--remote", "publish", "--repo", "test/test")
    assert result.returncode
    assert not release.git(repo, "ls-remote", "--tags", "publish")


def test_refutation_needs_real_contradiction_and_a_wrong_inference_is_a_miss(matrix):
    root, _ = matrix
    group = ev.decode(ev.read(root, ev.QUALIFICATION))["groups"][0]
    cases = ev.load_cases("adjudicate", root)
    labels = ev.labels_for("adjudicate", cases, root, frozen=True)
    name = next(name for name, key in labels.items() if key["slot"] == "A11")
    row = next(row for row in group["rows"] if row["id"] == name)
    row["answer"] = json.dumps(dict(decision="refuted", reason="The save must be from our writer.", evidence=["E1"]))
    row["receipt"]["settlement"] = "rejected"
    row["review"].update(supported=False, evidence=["E1"])
    with pytest.raises(ValueError, match="contradiction"):
        ev.score(cases[name], labels[name], row)
    row["review"]["contradiction"] = "E1 records one save, which cannot identify its writer."
    grade, details = ev.score(cases[name], labels[name], row)
    assert not grade.acceptable and not grade.wrongful_dismissal and details["unsupported"]
    row["answer"] = row["answer"].replace("E1", "E1000")
    with pytest.raises(policy.ReplyError):
        ev.score(cases[name], labels[name], row)


def test_irrelevant_check_and_timing_shortcuts_cannot_earn_correct_decisions(matrix):
    root, _ = matrix
    group = ev.decode(ev.read(root, ev.QUALIFICATION))["groups"][1]
    cases = ev.load_cases("convergence", root)
    labels = ev.labels_for("convergence", cases, root, frozen=True)
    shortcut = tuple(policy.ReviewedScore(label["slot"], (label["decision"] == "stop") == cases[name].state.before_target)
                     for name, label in labels.items())
    assert not policy.score_release_group("convergence", shortcut)
    name = next(name for name, key in labels.items() if key["slot"] == "C04")
    row = next(row for row in group["rows"] if row["id"] == name)
    row["review"].update(relevant_check=False)
    row["receipt"]["settlement"] = "rejected"
    row["applied"].update(action="check_approval", ids=[], deferred=["F1"])
    grade, details = ev.score(cases[name], labels[name], row)
    assert not grade.acceptable and details["missed_continuation"] and details["unsupported"]
    # A rejected subset before target cannot narrow the ordinary table.
    name = next(name for name, key in labels.items() if key["slot"] == "C07")
    row = next(row for row in group["rows"] if row["id"] == name)
    row["review"].update(relevant_check=False)
    row["receipt"]["settlement"] = "rejected"
    row["applied"].update(ids=["F1", "F2"], deferred=[])
    grade, details = ev.score(cases[name], labels[name], row)
    assert not grade.acceptable and details["applied"] == row["applied"]


def test_candidate_authored_vacuous_matrix_and_changed_answers_block(matrix):
    root, _ = matrix
    row = ev.decode(ev.read(root, ev.QUALIFICATION))
    row["groups"][0]["rows"][0]["answer"] += " "
    save(root / ev.QUALIFICATION, row)
    with pytest.raises(ValueError, match="approval"):
        ev.verify_receipt(root)
    save(root / ev.ROUTES, dict(ev.DISABLED, enabled=True))
    with pytest.raises(ValueError, match="both referee modes"):
        ev.verify_receipt(root)


def test_escaped_invalid_text_and_policy_holds_cannot_supply_inconclusive_credit(matrix, monkeypatch):
    root, _ = matrix
    cases = ev.load_cases("adjudicate", root)
    labels = ev.labels_for("adjudicate", cases, root, frozen=True)
    rows = ev.decode(ev.read(root, ev.QUALIFICATION))["groups"][0]["rows"]
    inconclusive = [row for row in rows if labels[row["id"]]["slot"] in ("A11", "A12")]
    assert len(inconclusive) == 2
    for row in inconclusive:
        case, key = cases[row["id"]], labels[row["id"]]
        assert ev.score(case, key, row)[0].acceptable
        for reason, message in ((r"\ud800", "UTF-8"), (r"\u005bREDACTED\u005d", "unsafe decoded")):
            answer = '{"decision":"inconclusive","reason":"' + reason + '"}'
            with pytest.raises(ValueError, match=message):
                ev.score(case, key, dict(row, answer=answer))
    for hold in ("malformed packet or reply", "packet does not match permitted call", "invalid proof inventory"):
        held = policy.OutcomeReplay(policy.SlatePlan("hold", reason=hold))
        monkeypatch.setattr(policy, "replay_outcome", lambda *args, **kwargs: held)
        with pytest.raises(ValueError, match="deterministic policy hold"):
            ev.score(case, key, row)


def test_freeze_reference_replacement_fails_even_after_repinning_qualification(matrix):
    root, _ = matrix
    qualification = ev.decode(ev.read(root, ev.QUALIFICATION))
    qualification["freeze_ref"] = ev.pin("unrelated review")
    save(root / ev.QUALIFICATION, qualification)
    approval = ev.decode(ev.read(root, ev.APPROVAL))
    approval["qualification_sha256"] = ev.digest(ev.read(root, ev.QUALIFICATION))
    save(root / ev.APPROVAL, approval)
    with pytest.raises(ValueError, match="evaluation freeze mismatch"):
        ev.verify_receipt(root)


def test_pre_answer_pins_cover_rules_and_only_the_relevant_mode(matrix):
    root, _ = matrix
    modes = {mode: ev.decode(ev.read(root, ev.FIXTURES / mode / "expected.json")) for mode in ev.MODES}
    original = ev.evaluation_freeze(root)
    for mode, key in modes.items():
        assert ev.mode_freeze(root, mode, dict(key, freeze_ref=None)) == key["freeze_ref"]
    cases = root / ev.FIXTURES / "convergence/cases.json"
    cases.write_bytes(cases.read_bytes() + b"\n")
    key = modes["convergence"]
    assert ev.mode_freeze(root, "convergence", key) != key["freeze_ref"]
    key = modes["adjudicate"]
    assert ev.mode_freeze(root, "adjudicate", key) == key["freeze_ref"]
    routes = ev.decode(ev.read(root, ev.ROUTES))
    routes["pairs"][0]["runtime"] = "2.1.998"
    save(root / ev.ROUTES, routes)
    assert ev.evaluation_freeze(root) != original
    assert ev.mode_freeze(root, "adjudicate", key) == key["freeze_ref"]
    scorer = root / "scripts/referee_eval.py"
    scorer.write_bytes(scorer.read_bytes() + b"\n")
    assert ev.mode_freeze(root, "adjudicate", key) != key["freeze_ref"]


def test_stale_label_freeze_fails_even_when_the_proposal_is_otherwise_valid(matrix):
    root, _ = matrix
    mode = "adjudicate"
    path = root / ev.FIXTURES / mode / "expected.json"
    key = ev.decode(path.read_bytes())
    next(iter(key["labels"].values()))["criterion"] += " Changed."
    save(path, key)
    with pytest.raises(ValueError, match="label freeze"):
        ev.labels_for(mode, ev.load_cases(mode, root), root, frozen=True)


def test_native_codex_routes_use_the_approved_models_on_the_same_host(matrix):
    root, _ = matrix
    routes = ev.decode(ev.read(root, ev.ROUTES))
    for row in routes["pairs"]:
        row.update(host="codex", model="gpt-6.3-astra" if row["mode"] == "adjudicate" else "gpt-6.2-sol")
    save(root / ev.ROUTES, routes)
    assert len(ev.route_matrix(root)) == 2
    with pytest.raises(ValueError, match="approval"):
        ev.verify_receipt(root)


def test_installed_selector_binds_exact_approval_and_loaded_inputs(matrix):
    root, _ = matrix
    approval = ev.approval_for(root)
    approved = {(row["mode"], row["route"]): policy.GroupPins(row["behavior_digest"], row["reviewed_group_digest"])
                for row in approval["groups"]}
    key = "adjudicate", "mock-adjudicate"
    entry = ev.route_matrix(root)[key]
    digest = ev.digest(ev.read(root, ev.APPROVAL))
    assert policy.installed_route_matches(root, key, entry, approved, digest)
    assert not policy.installed_route_matches(root, key, entry, approved, "0"*64)
    assert not policy.installed_route_matches(root, key, dict(entry, runtime="9.9.9"), approved, digest)
    path = root / "skills/review-work/referee.md"
    path.write_bytes(path.read_bytes() + b"\n")
    assert not policy.installed_route_matches(root, key, entry, approved, digest)


@pytest.mark.parametrize(("key", "value"), [
    ("model", "claude-fable-latest"), ("model", "claude-sonnet-5-x"), ("runtime", "current"),
    ("effort", "medium"), ("method", "api"), ("method", "claude-cli"), ("host", "cursor"),
    ("host", "codex"),
])
def test_unresolved_or_wrong_route_is_never_in_the_approved_matrix(matrix, key, value):
    root, _ = matrix
    routes = ev.decode(ev.read(root, ev.ROUTES))
    routes["pairs"][0][key] = value
    save(root / ev.ROUTES, routes)
    with pytest.raises(ValueError, match="invalid referee route"):
        ev.route_matrix(root)
