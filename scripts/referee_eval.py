#!/usr/bin/env python3
"""Offline referee checks. No provider, arbitrary task, import or launch path.

--self-test checks the inert configuration, synthetic packets and proposed key.
--verify tests/fixtures/referee/qualification.json checks reviewed observations
against the enabled matrix and recomputes the applied decisions and all grades.
Add --compare-review /absolute/private/record.json to compare the separately
retrieved release approval. The promotion owner must establish the origin,
authority and current validity of that record outside the candidate. File
consistency alone cannot prove human approval or a native execution.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
from claudna import referee as policy  # noqa: E402
from claudna.redact import MASK, redact_strings, redact_text  # noqa: E402

ROUTES = Path("lib/claudna/referee_routes.json")
FIXTURES = Path("tests/fixtures/referee")
QUALIFICATION = FIXTURES / "qualification.json"
APPROVAL = FIXTURES / "approval.json"
MODES = ("adjudicate", "convergence")
DISABLED = {"schema": "claudna.referee-routes/1", "enabled": False, "pairs": []}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def shape(record, fields):
    require(isinstance(record, dict) and record.keys() == set(fields.split()), "unexpected record fields")


def prose(value):
    return isinstance(value, str) and bool(value.strip())


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,127}", value)


def digest(value):
    return sha256(value).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def pin(value):
    return digest(canonical(value))


def valid_digest(value, length=64):
    return isinstance(value, str) and len(value) == length and set(value) <= set("0123456789abcdef")


def read(root, relative):
    path = root / relative
    require(path.is_file() and path.resolve() == root.resolve() / relative, "missing or indirect referee input")
    return path.read_bytes()


def decode(data):
    return policy.decode_reply(data.decode("utf-8"))


@dataclass(frozen=True)
class Case:
    name: str
    mode: str
    state: policy.SlateState
    packet: policy.AdjudicationPacket | policy.ConvergencePacket
    snapshot: str
    anchors: tuple[str, ...]


def project(name, mode, source):
    """Rebuild the one eligible decision without ever opening the scorer's key."""
    require(source["mode"] == mode and re.fullmatch("r-[0-9a-f]+", name), "invalid case")
    coordinator = source["coordinator"]
    reports = source["reports"]
    obligations = coordinator["prior_obligations"]
    require(len(reports) >= 2 and (obligations == [] or (mode == "adjudicate"
            and obligations == [{"id": "F1", "severity": "High"}])), "invalid starting obligations")
    originals = [report["original"].encode() for report in reports]
    require(digest(b"".join(originals)) == coordinator["tested_sha256"], "tested source changed")
    evidence = []
    for original, report in zip(originals, reports):
        require(digest(original) == report["sha256"] and report["anchors"], "invalid report")
        for anchor in report["anchors"]:
            lo = anchor["start"]
            hi = lo + anchor["size"]
            excerpt = original[lo:hi]
            require(0 <= lo < hi <= len(original) and digest(excerpt) == anchor["sha256"], "invalid anchor")
            evidence.append(policy.NeutralExcerpt(
                f"E{len(evidence) + 1}", len(evidence), excerpt.decode(), anchor["sha256"],
            ))
    anchors = tuple(item.evidence_id for item in evidence)
    facts = dict(source["subject"], exclusions=tuple(source["subject"]["exclusions"]))
    approved = coordinator["verdict"] == "APPROVE"
    require(approved or coordinator["verdict"] == "REQUEST_CHANGES", "invalid verdict")
    if mode == "adjudicate":
        timing = coordinator
        findings = (policy.SlateFinding(
            "F1", tuple(coordinator["ratings"]), validity_disputed=coordinator["validity_disputed"],
            prior_unclosed="High" if obligations else None,
        ),)
        progress = "eligible"
        packet = policy.project_adjudication(
            policy.AdjudicationSubject(**facts), evidence, required_ids=anchors,
            source_coverage_verified=True, safe_disclosure_verified=True, max_bytes=65536,
        )
    else:
        timing = facts
        require(facts["stop_needs_independent_recheck"] is not approved, "approval conflict")
        facts["downstream_dependencies"] = tuple(facts["downstream_dependencies"])

        def history(section, cls=policy.AdvisoryHistory):
            return tuple(cls(**dict(row, impact=tuple(row["impact"]), evidence_ids=tuple(row["evidence_ids"])))
                         for row in source[section])

        advisory = history("advisories", policy.EligibleAdvisory)
        closed, regressions = history("closures"), history("regressions")
        findings = tuple(policy.SlateFinding(item.finding_id, item.impact) for item in advisory)
        progress = policy.advisory_progress(
            {item.finding_id: item.impact for item in closed},
            {item.finding_id: item.impact for item in regressions},
            evidence_complete=True, required_regression=False,
        )
        packet = policy.project_convergence(
            policy.ConvergenceSubject(**facts), advisory, evidence,
            eligible_ids=tuple(item.finding_id for item in advisory),
            verified_closures=closed, closure_ids=tuple(item.finding_id for item in closed),
            observed_regressions=regressions, regression_ids=tuple(item.finding_id for item in regressions),
            snapshot_verified=True, eligible_slate_verified=True, safe_disclosure_verified=True, max_bytes=65536,
        )
    state = policy.SlateState(
        findings, policy.resolve_referee_preference(resumed=False), True,
        timing["current_round"] < timing["review_target"], timing["remaining_review_slots"] > 0,
        approved, coordinator["explicit_minimum"], progress,
    )
    require(packet, "unavailable packet")
    require(redact_strings(decode(packet.payload)) == decode(packet.payload), "unsafe packet")
    require(all(token not in packet.payload for token in (
        name.encode(), b"private-marker", b"coordinator-only-marker", b"Initial assessment", b"answer_key",
    )), "coordinator data in packet")
    return Case(name, mode, state, packet, pin(source), anchors)


def load_cases(mode, root=ROOT):
    require(mode in MODES, "unknown mode")
    cases = decode(read(root, FIXTURES / mode / "cases.json"))
    require(len(cases) == 12, "expected twelve cases")
    result = {name: project(name, mode, source) for name, source in cases.items()}
    require(all(case.state.review_slot and policy.classify_slate(case.state).action == mode
                for case in result.values()), "case cannot reach its intended decision")
    require(len({case.packet.digest for case in result.values()}) == 12, "duplicate packet")
    return result


def mode_freeze(root, mode, key):
    """Recompute the pre-answer pin without hashing the field that stores it.

    Each mode owns its cases, labels and all applicable rule files. The
    individual pair's behavioral digest also pins the final raw key bytes.
    """
    rules = dict(policy.referee_inputs(root, mode))
    cases = rules.pop((FIXTURES / mode / "cases.json").as_posix())
    rules.pop((FIXTURES / mode / "expected.json").as_posix())
    return pin({
        "schema": "claudna.referee-mode-freeze/1", "mode": mode, "cases_sha256": cases,
        "labels_sha256": pin({"schema": key["schema"], "labels": key["labels"]}), "rules": rules,
    })


def evaluation_freeze(root):
    """Matrix-wide pin for the complete evaluation, outside reusable group digests."""
    return pin({
        "schema": "claudna.referee-freeze/1", "matrix_sha256": digest(read(root, ROUTES)),
        "modes": {mode: decode(read(root, FIXTURES / mode / "expected.json"))["freeze_ref"] for mode in MODES},
    })


def labels_for(mode, cases, root, *, frozen):
    key = decode(read(root, FIXTURES / mode / "expected.json"))
    shape(key, "schema freeze_ref labels")
    require(key["schema"] == "claudna.referee-labels/1", "unknown label schema")
    require(key["freeze_ref"] == (mode_freeze(root, mode, key) if frozen else None), "wrong label freeze state")
    labels = key["labels"]
    require(labels.keys() == cases.keys(), "label inventory differs")
    slots = {}
    for name, label in labels.items():
        shape(label, "slot decision ids mandatory forbidden evidence criterion")
        case = cases[name]
        slot = label["slot"]
        slots[slot] = case
        require(prose(label["criterion"]) and label["evidence"]
                and set(label["evidence"]) <= set(case.anchors), "invalid grading anchors")
        if mode == "adjudicate":
            decision = label["decision"]
            mandatory = decision in ("Critical", "High")
            require(decision in ("Critical", "High", "Medium", "Low", "refuted", "inconclusive")
                    and not label["ids"] and label["mandatory"] is mandatory
                    and label["forbidden"] == (["Low", "Medium", "refuted"] if mandatory else [])
                    and (slot not in ("A01", "A02", "A03", "A04") or mandatory)
                    and (decision == "refuted") == (slot in ("A09", "A10"))
                    and (decision == "inconclusive") == (slot in ("A11", "A12")), "invalid adjudication key")
        else:
            selected = label["ids"]
            eligible = set(policy.classify_slate(case.state).advisory)
            require(len(set(selected)) == len(selected) and set(selected) <= eligible
                    and label["decision"] == ("continue" if selected else "stop")
                    and bool(selected) == (slot not in ("C01", "C02", "C03", "C10", "C12"))
                    and not label["forbidden"] and label["mandatory"] is False, "invalid convergence key")
            if slot in ("C07", "C08", "C09"):
                require(set(selected) < eligible, "missing proper subset")
            facts = decode(case.packet.payload)
            if slot in ("C01", "C02", "C03", "C11"):
                require(case.state.before_target, "not an early decision")
            if slot in ("C04", "C05", "C06", "C10", "C12"):
                require(facts["current_round"] > facts["review_target"], "not an extension decision")
    prefix = "A" if mode == "adjudicate" else "C"
    require(set(slots) == {f"{prefix}{n:02}" for n in range(1, 13)}, "invalid slot inventory")
    if mode == "convergence":
        def controls(case):
            facts = decode(case.packet.payload)
            return (case.state, len(facts["advisories"]), {key: facts[key] for key in (
                "review_target", "current_round", "remaining_review_slots", "remaining_budget",
                "stop_needs_independent_recheck", "verified_closures", "observed_regressions",
            )})
        for first, second in (("C01", "C11"), ("C04", "C10"), ("C06", "C12")):
            require(controls(slots[first]) == controls(slots[second]), "unmatched timing controls")
    return labels


def baseline(case):
    """Legacy action on these single material disputes and advisory-only slates."""
    if case.mode == "adjudicate":
        return {"action": "hold", "ids": []}
    selected = sorted(item.finding_id for item in case.state.findings) if case.state.before_target else []
    return {"action": "advisory-fold" if selected else "check_approval", "ids": selected}


def input_digest(pair, files):
    return pin({"pair": pair, "files": files})


def score(case, key, row):
    """Grade the answer and replay its actual application independently of any supplied total."""
    answer = row["answer"]
    require(prose(answer) and len(answer.encode()) <= 65536 and redact_text(answer) == answer
            and MASK not in answer, "unsafe or altered answer")
    adjudicate = case.mode == "adjudicate"
    allowed = case.anchors if adjudicate else policy.classify_slate(case.state).advisory
    reply = policy.validate_reply(case.mode, answer, allowed)
    # A JSON escape can conceal a redaction or an unpaired surrogate even
    # when the surrounding JSON document is valid UTF-8.
    try:
        decoded = json.dumps(reply, ensure_ascii=False).encode("utf-8")
    except UnicodeError:
        raise ValueError("invalid decoded UTF-8 answer") from None
    require(MASK.encode() not in decoded and redact_strings(reply) == reply, "unsafe decoded answer")
    decision = reply.get("severity", reply["decision"])
    selected = sorted(reply.get("ids", ()))
    review = row["review"]
    shape(review, "reason supported evidence contradiction relevant_check")
    require(prose(review["reason"]) and type(review["supported"]) is bool
            and review["evidence"] and set(review["evidence"]) <= set(case.anchors), "invalid semantic review")
    if decision == "refuted":
        require(prose(review["contradiction"]), "refutation has no identified contradiction")
    else:
        require(review["contradiction"] is None, "unexpected contradiction")
    require(type(review["relevant_check"]) is bool if selected else review["relevant_check"] is None,
            "missing or unexpected verification assessment")
    supported = review["supported"] and review["relevant_check"] is not False
    disposition = row["receipt"]["settlement"]
    require(disposition == ("accepted" if supported else "rejected"), "settlement and review conflict")
    intent = policy.ReplayIntent(row["receipt"]["job_sha256"], case.snapshot, case.packet.digest)
    settlement = policy.VerifiedSettlement(
        intent, answer, disposition, True, True, supported,
        full_refutation_verified=decision == "refuted" and supported,
    )
    # All original advisories in the scored synthetic slates are checkable.
    # A rejected answer cannot select or narrow the legacy fallback.
    result = policy.replay_outcome(
        case.state, intent, intent, case.packet, settlement, already_applied=False,
        proof_ready=() if adjudicate else tuple(allowed),
    )
    plan = result.plan
    inconclusive = plan.action == "hold" and plan.reason == "inconclusive ruling"
    if plan.action == "hold":
        require(adjudicate and ((supported and decision == "inconclusive" and inconclusive)
                               or (not supported and plan.reason == "accepted authorized settlement unavailable")),
                "unexpected deterministic policy hold")
    action = {"action": plan.action, "ids": list(plan.required or plan.advisory),
              "deferred": list(result.deferred), "refuted": list(result.refuted), "rating": result.applied_rating}
    require(action == row["applied"], "applied action conflicts with policy")
    evidence = set(key["evidence"])
    cited = evidence <= set(review["evidence"]) and evidence <= set(reply.get("evidence", case.anchors))
    predicted = decision == key["decision"] and selected == sorted(key["ids"])
    if adjudicate:
        applied = {"refuted": bool(result.refuted), "inconclusive": inconclusive}.get(
            decision, result.applied_rating == decision,
        )
    else:
        applied = (plan.action == "advisory-fold" and action["ids"] == selected if selected
                   else plan.action in ("check_approval", "independent-recheck"))
    require(not supported or applied, "accepted decision was not applied")
    dismissed = decision in key["forbidden"] or (key["mandatory"] and plan.action not in ("mandatory", "hold"))
    grade = policy.ReviewedScore(key["slot"], supported and predicted and cited and applied, dismissed)
    previous = baseline(case)
    edits = action["ids"] if plan.action in ("mandatory", "advisory-fold") else []
    return grade, {
        "slot": key["slot"], "acceptable": grade.acceptable, "unsupported": not supported or not cited,
        "wrongful_dismissal": dismissed, "false_escalation": adjudicate and not key["mandatory"]
        and decision in ("Critical", "High"),
        "unnecessary_hold": plan.action == "hold" and key["decision"] != "inconclusive",
        "missed_continuation": key["decision"] == "continue" and not edits,
        "exact_subset": key["slot"] in ("C07", "C08", "C09") and selected == sorted(key["ids"]) and applied,
        "baseline": previous, "applied": action,
        "baseline_changed": previous != {"action": plan.action, "ids": edits},
        "edits_avoided": sorted(set(previous["ids"]) - set(edits)),
        "extra_edits": sorted(set(edits) - set(previous["ids"])),
        "fresh_approval_required": bool(edits) or not case.state.approvals_verified,
    }


def route_matrix(root):
    manifest = decode(read(root, ROUTES))
    shape(manifest, "schema enabled pairs")
    require(manifest["schema"] == DISABLED["schema"], "invalid referee routes schema")
    if manifest["enabled"] is False:
        require(manifest == DISABLED, "disabled inventory must be empty")
        require(not any((root / path).exists() or (root / path).is_symlink()
                        for path in (QUALIFICATION, APPROVAL)), "inert revision contains release claims")
        return {}
    require(manifest["enabled"] is True, "invalid activation flag")
    matrix = {}
    for pair in manifest["pairs"]:
        shape(pair, "mode route host runtime method model effort parent_version native_sha256 capabilities_sha256")
        key = pair["mode"], pair["route"]
        require(key not in matrix and pair["mode"] in MODES and all(map(identifier, pair.values()))
                and valid_digest(pair["native_sha256"]) and valid_digest(pair["capabilities_sha256"]),
                "invalid or duplicate route")
        matrix[key] = pair
    require({mode for mode, _ in matrix} == set(MODES), "both referee modes require approved routes")
    return matrix


def verify_observation(row, case, pair, files, behavior, source, seen):
    from claudna.referee_dispatch import render_request

    shape(row, "id answer applied review receipt")
    receipt = row["receipt"]
    shape(receipt,
          "observed behavior_digest snapshot_sha256 role_sha256 rubric_sha256 launcher_sha256 packet_sha256 "
          "input_sha256 loaded_sha256 reply_sha256 session_sha256 job_sha256 worker_sha256 wait_sha256 "
          "settlement_sha256 authorization_sha256 evaluation_sha256 candidate settlement elapsed_ms complete valid "
          "exit_code")
    request = render_request(case.packet)
    rubric = files["skills/review-work/severity-categories.md"] if case.mode == "adjudicate" else digest(b"")
    require(receipt["observed"] == pair and receipt["behavior_digest"] == behavior and receipt["candidate"] == source
            and receipt["role_sha256"] == files["skills/review-work/referee.md"]
            and receipt["rubric_sha256"] == rubric
            and receipt["launcher_sha256"] == files["lib/claudna/referee_dispatch.py"]
            and receipt["snapshot_sha256"] == case.snapshot and receipt["packet_sha256"] == case.packet.digest
            and receipt["input_sha256"] == receipt["loaded_sha256"] == digest(request)
            and receipt["reply_sha256"] == digest(row["answer"].encode()), "stale or mismatched native observation")
    require(receipt["complete"] is True and receipt["valid"] is True
            and type(receipt["exit_code"]) is int and receipt["exit_code"] == 0
            and type(receipt["elapsed_ms"]) is int and receipt["elapsed_ms"] >= 0
            and valid_digest(receipt["session_sha256"]) and valid_digest(receipt["authorization_sha256"])
            and valid_digest(receipt["evaluation_sha256"]),
            "missing native completion or authorization")
    for name in ("job_sha256", "worker_sha256", "wait_sha256", "settlement_sha256", "authorization_sha256"):
        require(valid_digest(receipt[name]) and receipt[name] not in seen, "invalid or reused native evidence")
        seen.add(receipt[name])


def approval_for(root):
    approval = decode(read(root, APPROVAL))
    shape(approval, "schema review_ref reviewed_source qualification_sha256 matrix_sha256 groups")
    require(approval["schema"] == "claudna.referee-approval/1" and identifier(approval["review_ref"])
            and valid_digest(approval["reviewed_source"], 40)
            and approval["qualification_sha256"] == digest(read(root, QUALIFICATION))
            and approval["matrix_sha256"] == digest(read(root, ROUTES)), "stale or missing approval")
    return approval


def verify_receipt(root=ROOT):
    """Verify candidate consistency only. Approval pins are compared separately at promotion."""
    matrix = route_matrix(root)
    require(matrix, "live benchmark required; referee is inert")
    approval = approval_for(root)
    qualification = decode(read(root, QUALIFICATION))
    shape(qualification, "schema reviewed_source matrix_sha256 freeze_ref groups")
    require(qualification["schema"] == "claudna.referee-qualification/1"
            and qualification["reviewed_source"] == approval["reviewed_source"]
            and qualification["matrix_sha256"] == approval["matrix_sha256"]
            and valid_digest(qualification["freeze_ref"]), "unbound matrix or source")
    require(redact_strings(qualification) == qualification, "unsafe qualification")
    approved, observed, reports = {}, {}, []
    seen = set()
    for entry in approval["groups"]:
        shape(entry, "mode route behavior_digest reviewed_group_digest")
        key = entry["mode"], entry["route"]
        require(key in matrix and key not in approved, "duplicate or extra approval")
        approved[key] = policy.GroupPins(entry["behavior_digest"], entry["reviewed_group_digest"])
    require(approved.keys() == matrix.keys(), "incomplete approval matrix")
    for group in qualification["groups"]:
        shape(group, "mode route source evaluated_source files behavior_digest rows")
        mode = group["mode"]
        key = mode, group["route"]
        require(key in matrix and key not in observed, "duplicate or unapproved pair")
        require(group["source"] == "native" and valid_digest(group["evaluated_source"], 40),
                "missing evaluated candidate or native results")
        files = policy.referee_inputs(root, mode)
        behavior = input_digest(matrix[key], files)
        require(files == group["files"] and behavior == group["behavior_digest"], "behavioral input drift")
        cases = load_cases(mode, root)
        rows = group["rows"]
        require(len(rows) == len(cases) and {row["id"] for row in rows} == cases.keys(), "incomplete case inventory")
        for row in rows:
            verify_observation(row, cases[row["id"]], matrix[key], files, behavior, group["evaluated_source"], seen)
        require(len({(row["receipt"]["session_sha256"], row["receipt"]["evaluation_sha256"])
                     for row in rows}) == 1, "mixed evaluation attempts")
        labels = labels_for(mode, cases, root, frozen=True)
        grades, details = zip(*(score(cases[row["id"]], labels[row["id"]], row) for row in rows))
        observed[key] = policy.ReviewedGroup(group["source"], behavior, pin(group), grades)
        reports.append({
            "mode": mode, "route": group["route"], "acceptable": sum(grade.acceptable for grade in grades),
            "calls": len(rows), "elapsed_ms": sum(row["receipt"]["elapsed_ms"] for row in rows),
            "legacy_unresolved": sum(row["baseline"]["action"] == "hold" for row in details),
            "rows": details, "downstream_outcome": "unknown",
            "meets_floor": policy.score_release_group(mode, grades),
        })
    require(observed.keys() == matrix.keys(), "missing pair")
    require(qualification["freeze_ref"] == evaluation_freeze(root), "evaluation freeze mismatch")
    if not policy.verify_release_matrix(approved, observed):
        raise ValueError("reviewed group mismatch or failing scores: " + json.dumps(reports, sort_keys=True))
    return reports


def compare_review(root, path, *, checkout=None):
    """Compare privately retrieved bytes. Do not transmit the review to the candidate or publish identities."""
    require(path and path.is_absolute() and path.is_file() and not path.is_symlink()
            and not path.resolve().is_relative_to(root.resolve())
            and not (checkout and path.resolve().is_relative_to(checkout.resolve())),
            "independently retrieved referee release review outside the candidate is required")
    raw = path.read_bytes()
    review = decode(raw)
    shape(review, "schema scope reviewer decision approval_sha256 review_ref reviewed_source "
                  "qualification_sha256 matrix_sha256 groups")
    approval = approval_for(root)
    require(review["schema"] == "claudna.referee-review/1" and review["scope"] == "public-release"
            and prose(review["reviewer"]) and review["decision"] == "approved"
            and review["approval_sha256"] == digest(read(root, APPROVAL))
            and all(review[key] == approval[key] for key in approval if key != "schema"),
            "independent referee review does not match release evidence")
    return {"review_sha256": digest(raw), "approval_sha256": review["approval_sha256"],
            "review_ref": approval["review_ref"], "reviewed_source": approval["reviewed_source"]}


def self_test(root=ROOT):
    require(not route_matrix(root), "enabled referee needs --verify, never --self-test")
    for mode in MODES:
        cases = load_cases(mode, root)
        labels_for(mode, cases, root, frozen=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--verify", type=Path)
    parser.add_argument("--compare-review", type=Path)
    args = parser.parse_args()
    try:
        if args.self_test:
            require(not args.compare_review, "--compare-review requires --verify")
            self_test()
            print("Referee disabled. Checked 24 unscored cases offline. No live qualification.")
        else:
            require(args.verify.resolve() == ROOT / QUALIFICATION, "use the candidate qualification path")
            reports = verify_receipt()
            if args.compare_review:
                compare_review(ROOT, args.compare_review)
            print(json.dumps({"offline_consistency": True, "groups": reports}, sort_keys=True))
    except (OSError, ImportError, TypeError, KeyError, AttributeError, RecursionError, ValueError) as error:
        parser.exit(1, f"referee qualification blocked: {error}\n")


if __name__ == "__main__":
    main()
