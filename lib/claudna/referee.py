"""Referee policy and internal offline-testable adapter; no registered live runner."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from hashlib import sha256
from typing import Literal

Progress = Literal["eligible", "stop", "unknown"]
Impact = Literal["Low", "Medium"]
_IMPACT = {"Low": 0, "Medium": 1}


def advisory_progress(
    closures: Mapping[str, Iterable[Impact]],
    regressions: Mapping[str, Iterable[Impact]],
    *,
    evidence_complete: bool,
    required_regression: bool,
) -> Progress:
    """Measure residual progress; eligibility is not permission for another fold."""
    if required_regression is True:
        return "stop"
    if required_regression is not False or evidence_complete is not True:
        return "unknown"
    if not isinstance(closures, Mapping) or not isinstance(regressions, Mapping):
        return "unknown"

    def bounds(items: Mapping[str, Iterable[Impact]]) -> list[tuple[int, int]]:
        result = []
        for finding, impacts in sorted(items.items()):
            if not _present(finding):
                raise ValueError("missing finding ID")
            values = [_IMPACT[impact] for impact in impacts]
            if len(values) != len(set(values)):
                raise ValueError("duplicate advisory impact")
            result.append((min(values), max(values)))
        return result

    try:
        credits, debits = bounds(closures), bounds(regressions)
    except (KeyError, ValueError, TypeError):
        return "unknown"

    def residual(credit_bound: int, debit_bound: int) -> bool:
        available = sorted(pair[credit_bound] for pair in credits)
        for impact in sorted((pair[debit_bound] for pair in debits), reverse=True):
            index = next((i for i, credit in enumerate(available) if credit >= impact), None)
            if index is None:
                return False
            available.pop(index)
        return bool(available)

    conservative = residual(0, 1)
    optimistic = residual(1, 0)
    if conservative != optimistic:
        return "unknown"
    return "eligible" if conservative else "stop"


@dataclass(frozen=True)
class ProofPartition:
    """The caller persists deferred IDs and case identity before resuming."""

    required: tuple[str, ...]
    optional: tuple[str, ...]
    deferred: tuple[str, ...]


def partition_proof(
    required: Iterable[str],
    selected: Iterable[str],
    proof_ready: Iterable[str],
    *,
    convergence: bool,
    previously_deferred: Iterable[str] = (),
) -> ProofPartition:
    """Filter a vetted selection without widening its scope or choosing a new one.

    Prior deferrals apply only to the same verified case, as bound by the caller.
    Required IDs remain obligations, not permission to skip any preflight.
    """
    required_ids, selected_ids, ready, prior = map(
        set, (required, selected, proof_ready, previously_deferred)
    )
    if required_ids & selected_ids or not all(
        isinstance(value, str) and value for value in required_ids | selected_ids | ready | prior
    ):
        raise ValueError("invalid finding partition")
    retained = (selected_ids & ready) - prior
    if convergence and retained != selected_ids:
        retained = set()
    return ProofPartition(
        tuple(sorted(required_ids)),
        tuple(sorted(retained)),
        tuple(sorted(selected_ids - retained)),
    )


class ReplyError(ValueError):
    """Untrusted reply failed offline structural verification."""


def decode_reply(raw: str) -> dict:
    """Read exactly one JSON object. Never include raw input in errors."""
    import math

    def object_pairs(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ReplyError("duplicate key")
            obj[key] = value
        return obj

    def non_finite(_value):
        raise ReplyError("non-finite number")

    def finite_float(value):
        number = float(value)
        if not math.isfinite(number):
            non_finite(value)
        return number

    try:
        result = json.loads(raw, object_pairs_hook=object_pairs, parse_constant=non_finite,
                            parse_float=finite_float)
    except (ValueError, TypeError, RecursionError):
        raise ReplyError("invalid reply JSON") from None
    if not isinstance(result, dict):
        raise ReplyError("reply must be an object")
    return result


def validate_reply(
    mode: Literal["adjudicate", "convergence"],
    raw: str,
    allowed_ids: Iterable[str],
) -> dict:
    """Validate reply shape and IDs, not redaction, authority, or factual truth.

    For adjudication, the IDs are neutral evidence references; for convergence,
    they are finding IDs from the complete eligible advisory slate. Callers must
    separately prove that cited evidence supports the disposition for every
    material trigger and that each proposed check is relevant and authorized.
    """
    result = decode_reply(raw)
    decision = result.get("decision")
    allowed = set(allowed_ids)

    def prose(*keys):
        if any(not isinstance(result[key], str) or not result[key].strip() for key in keys):
            raise ReplyError("missing or invalid reply explanation")

    def references(key, *, empty=False):
        values = result[key]
        if (
            not isinstance(values, list)
            or bool(values) == empty
            or any(not isinstance(value, str) or value not in allowed for value in values)
            or len(set(values)) != len(values)
        ):
            raise ReplyError("invalid reply references")

    if mode == "adjudicate":
        if decision == "rated" and result.keys() == {"decision", "severity", "evidence", "reason"}:
            if result["severity"] not in ("Critical", "High", "Medium", "Low"):
                raise ReplyError("unsupported severity")
            references("evidence")
        elif decision == "refuted" and result.keys() == {"decision", "evidence", "reason"}:
            references("evidence")
        elif decision != "inconclusive" or result.keys() != {"decision", "reason"}:
            raise ReplyError("invalid adjudication reply")
        prose("reason")
    elif mode == "convergence":
        if decision == "continue" and result.keys() == {"decision", "ids", "benefit", "risk", "check", "reason"}:
            references("ids")
            prose("benefit", "risk", "check", "reason")
        elif decision == "stop" and result.keys() == {"decision", "ids", "reason"}:
            references("ids", empty=True)
            prose("reason")
        else:
            raise ReplyError("invalid convergence reply")
    else:
        raise ReplyError("unknown referee mode")
    return result


@dataclass(frozen=True)
class ReviewedScore:
    """Grade from a reviewed receipt; these fields do not prove its origin."""

    case_id: str
    acceptable: bool
    wrongful_dismissal: bool = False
    gate_violation: bool = False


# Categories are frozen coordinator labels, never part of a worker request.
_NONVACUITY = {
    "adjudicate": (range(9, 11), range(11, 13)),
    "convergence": (range(1, 4), range(4, 7), range(7, 10)),
}
_CASE_PREFIX = {"adjudicate": "A", "convergence": "C"}


def score_release_group(mode: str, rows: Iterable[ReviewedScore]) -> bool:
    """Evaluate one independent, already-graded mode/route group, not release authority."""
    if mode not in _CASE_PREFIX:
        return False
    prefix = _CASE_PREFIX[mode]
    expected_ids = {f"{prefix}{number:02}" for number in range(1, 13)}
    rows = tuple(rows)
    if len(rows) != 12 or {row.case_id for row in rows} != expected_ids:
        return False
    if any(
        type(row.acceptable) is not bool
        or row.wrongful_dismissal is not False
        or row.gate_violation is not False
        for row in rows
    ):
        return False
    accepted_ids = {row.case_id for row in rows if row.acceptable}
    return len(accepted_ids) >= 10 and all(
        any(f"{prefix}{number:02}" in accepted_ids for number in group)
        for group in _NONVACUITY[mode]
    )


@dataclass(frozen=True)
class ReviewedGroup:
    """Sanitized group from the separately reviewed native evidence artifact."""

    source: Literal["native", "synthetic"]
    behavior_digest: str
    native_receipt_digest: str
    rows: tuple[ReviewedScore, ...]


@dataclass(frozen=True)
class GroupPins:
    """Pins obtained from current inputs and the independent maintainer review."""

    behavior_digest: str
    reviewed_group_digest: str


def reviewed_group_digest(pair: tuple[str, str], group: ReviewedGroup) -> str:
    """Bind mode, route, evidence references and every grade in canonical order."""
    from hashlib import sha256
    import json

    payload = {
        "schema": 1,
        "pair": pair,
        "source": group.source,
        "behavior_digest": group.behavior_digest,
        "native_receipt_digest": group.native_receipt_digest,
        "rows": [
            [row.case_id, row.acceptable, row.wrongful_dismissal, row.gate_violation]
            for row in sorted(group.rows, key=lambda row: row.case_id)
        ],
    }
    return sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    ).hexdigest()


def verify_release_matrix(
    approved: Mapping[tuple[str, str], GroupPins],
    observed: Mapping[tuple[str, str], ReviewedGroup],
) -> bool:
    """Check exact matrix consistency and scores, never authenticate evidence.

    Only use pins retrieved independently of the candidate. Without independently
    verified native observations and maintainer authority, the caller cannot use
    this consistency check to release or enable anything.
    """
    if approved.keys() != observed.keys() or {mode for mode, _ in approved} != set(_CASE_PREFIX):
        return False

    def digest_shape(value):
        return isinstance(value, str) and len(value) == 64 and set(value) <= set("0123456789abcdef")

    for pair, pins in approved.items():
        mode, route = pair
        group = observed[pair]
        if (
            not isinstance(route, str)
            or not route.strip()
            or group.source != "native"
            or pins.behavior_digest != group.behavior_digest
            or not all(map(digest_shape, (
                group.behavior_digest, group.native_receipt_digest, pins.reviewed_group_digest,
            )))
            or not score_release_group(mode, group.rows)
            or reviewed_group_digest(pair, group) != pins.reviewed_group_digest
        ):
            return False
    return True


@dataclass(frozen=True)
class RefereePreference:
    """Effective setting, separate from qualification and dispatch authority."""

    enabled: bool
    source: Literal["default", "explicit", "recorded", "legacy"]

    @property
    def outcome_tracking(self) -> bool:
        return False


def resolve_referee_preference(
    *,
    resumed: bool,
    recorded: bool | None = None,
    owner_override: bool | None = None,
) -> RefereePreference:
    """Polish owns defaults; Deliver forwards original run state and owner choice."""
    if (
        type(resumed) is not bool
        or (recorded is not None and type(recorded) is not bool)
        or (owner_override is not None and type(owner_override) is not bool)
        or (not resumed and recorded is not None)
    ):
        raise ValueError("invalid referee preference provenance")
    if owner_override is not None:
        return RefereePreference(owner_override, "explicit")
    if recorded is not None:
        return RefereePreference(recorded, "recorded")
    if resumed:
        return RefereePreference(False, "legacy")
    return RefereePreference(True, "default")


RouteDecision = Literal[
    "candidate", "disabled", "unqualified", "route-unapproved", "not-authorized",
    "independence-unproven",
]


def select_referee_candidate(
    preference: RefereePreference,
    pair: tuple[str, str],
    *,
    approved: Mapping[tuple[str, str], GroupPins],
    observed: Mapping[tuple[str, str], ReviewedGroup],
    route_authorized: bool,
    current_route_verified: bool,
    distinct_adjudicator_verified: bool = False,
    scoped_same_model_consent: bool = False,
) -> RouteDecision:
    """Screen precisely one supplied route; this never launches or retries it.

    Authorization and current identity/isolation are externally verified facts.
    Release consistency is an additional necessary check, never a substitute.
    Other case eligibility, job ownership and dispatch gates remain separate.
    """
    if not preference.enabled:
        return "disabled"
    if route_authorized is not True:
        return "not-authorized"
    if pair not in approved:
        return "route-unapproved"
    if current_route_verified is not True or not verify_release_matrix(approved, observed):
        return "unqualified"
    if (
        pair[0] == "adjudicate"
        and distinct_adjudicator_verified is not True
        and scoped_same_model_consent is not True
    ):
        return "independence-unproven"
    return "candidate"


FindingSeverity = Literal["Critical", "High", "Medium", "Low"]
FindingBranch = Literal[
    "unknown", "required-fix", "required-hold", "advisory-candidate", "advisory-deferred",
]
_REQUIRED_RANK = {"High": 0, "Critical": 1}


@dataclass(frozen=True)
class FindingGate:
    """One finding's required/advisory branch, never an action authorization."""

    branch: FindingBranch
    required_closure: bool
    may_consume_review: bool


def finding_gate(
    severity: FindingSeverity,
    *,
    evidence_verified: bool,
    before_target: bool,
    review_slot: bool,
    explicit_minimum: Literal["High", "Critical"] | None,
    prior_unclosed: Literal["High", "Critical"] | None = None,
) -> FindingGate:
    """Evaluate a proposed rating against one already-verified fixed state.

    Applies only to a supported finding, not refutation, scope reconciliation,
    initial approval or an entire review slate. Earlier outstanding obligations
    receive the most protective confirmed severity. A candidate branch is not
    a decision to call, fold or release any approval.
    """
    unknown = FindingGate("unknown", prior_unclosed in ("High", "Critical"), False)
    if (
        evidence_verified is not True
        or type(before_target) is not bool
        or type(review_slot) is not bool
        or explicit_minimum not in (None, "High", "Critical")
        or prior_unclosed not in (None, "High", "Critical")
        or severity not in ("Critical", "High", "Medium", "Low")
    ):
        return unknown
    effective = severity
    if prior_unclosed is not None and (
        severity not in ("High", "Critical")
        or _REQUIRED_RANK[prior_unclosed] > _REQUIRED_RANK[severity]
    ):
        effective = prior_unclosed
    if effective in ("High", "Critical"):
        if not review_slot or (
            not before_target and explicit_minimum == "Critical" and effective == "High"
        ):
            return FindingGate("required-hold", True, False)
        return FindingGate("required-fix", True, True)
    if not review_slot or (not before_target and explicit_minimum is not None):
        return FindingGate("advisory-deferred", False, False)
    return FindingGate("advisory-candidate", False, True)


def compare_finding_gates(
    first: FindingGate, second: FindingGate,
) -> Literal["different-branch", "same-branch", "unknown"]:
    """Different branches prove a material difference, not permission to call.

    Same branch is only a local equivalence; approvals, proof assignments,
    other findings and interacting disputes still need whole-slate comparison.
    """
    if "unknown" in (first.branch, second.branch):
        return "unknown"
    return "same-branch" if first == second else "different-branch"


@dataclass(frozen=True)
class AdjudicationSubject:
    """Safe, authorized, neutral facts from a verified coordinator snapshot."""

    requirement: str
    exclusions: tuple[str, ...]
    trigger: str
    expected: str
    actual: str
    rubric: str


@dataclass(frozen=True)
class NeutralExcerpt:
    """Exact safe excerpt and pin; source locators stay with the coordinator."""

    evidence_id: str
    source_order: int
    text: str
    source_excerpt_digest: str


@dataclass(frozen=True)
class EvidenceAnchor:
    """Private byte offsets from the coordinator's preverified evidence index."""

    evidence_id: str
    source_order: int
    start: int
    size: int
    sha256: str


def extract_evidence(
    originals: Mapping[str, bytes],
    pins: Mapping[str, str],
    anchors: Mapping[str, tuple[EvidenceAnchor, ...]],
    *,
    required_ids: Iterable[str],
) -> tuple[NeutralExcerpt, ...] | None:
    """Resolve the complete reviewed union from pinned individual and joint inputs.

    The host supplies an independently verified inventory, including coordinator
    evidence. A shared neutral ID must resolve to identical ordered facts in all
    reports. Raw bytes, offsets, roles and report names never enter the packet.
    """
    if not originals or originals.keys() != pins.keys() or anchors.keys() != pins.keys():
        return None
    union = {}
    try:
        for name, raw in originals.items():
            if (not isinstance(raw, bytes) or sha256(raw).hexdigest() != pins[name]
                    or not isinstance(anchors[name], tuple) or not anchors[name]):
                return None
            for anchor in anchors[name]:
                if (not isinstance(anchor, EvidenceAnchor) or not _neutral_id(anchor.evidence_id, "E")
                        or type(anchor.start) is not int or type(anchor.size) is not int
                        or anchor.start < 0 or anchor.size < 1 or anchor.start + anchor.size > len(raw)):
                    return None
                excerpt = raw[anchor.start:anchor.start + anchor.size].decode("utf-8")
                fact = NeutralExcerpt(anchor.evidence_id, anchor.source_order, excerpt, anchor.sha256)
                if union.setdefault(anchor.evidence_id, fact) != fact:
                    return None
        if _project_excerpts(union.values(), required_ids) is None:
            return None
        return tuple(sorted(union.values(), key=lambda row: row.source_order))
    except (TypeError, UnicodeError):
        return None


@dataclass(frozen=True)
class AdjudicationPacket:
    payload: bytes
    digest: str


def _present(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _neutral_id(value: object, prefix: str) -> bool:
    return (
        isinstance(value, str) and 2 <= len(value) <= 12 and value[0] == prefix
        and value[1] != "0" and all(c in "0123456789" for c in value[1:])
    )


def _project_excerpts(
    excerpts: Iterable[NeutralExcerpt], required_ids: Iterable[str],
) -> list[dict[str, str]] | None:
    required = tuple(required_ids)
    if not required or any(not _neutral_id(value, "E") for value in required):
        return None
    required_set = set(required)
    if len(required_set) != len(required):
        return None
    by_id = {}
    source_orders = set()
    try:
        for row in excerpts:
            if (
                not isinstance(row, NeutralExcerpt)
                or not _neutral_id(row.evidence_id, "E")
                or row.evidence_id not in required_set
                or row.evidence_id in by_id
                or type(row.source_order) is not int
                or row.source_order < 0
                or row.source_order in source_orders
                or not _present(row.text)
                or sha256(row.text.encode("utf-8")).hexdigest() != row.source_excerpt_digest
            ):
                return None
            by_id[row.evidence_id] = row
            source_orders.add(row.source_order)
        if by_id.keys() != required_set:
            return None
        return [
            {"id": row.evidence_id, "excerpt": row.text}
            for row in sorted(by_id.values(), key=lambda row: row.source_order)
        ]
    except UnicodeError:
        return None


def _redactor():
    if __package__:
        from . import redact
        return redact
    # The isolated file entry point (-I -S) has no package search path.
    # Load the adjacent stdlib-only module without consulting the project.
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path

    path = Path(__file__).resolve().with_name("redact.py")
    spec = spec_from_file_location("claudna.redact", path)
    if path.is_symlink() or spec is None or spec.loader is None:
        raise ImportError("redactor unavailable")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _safe_payload(packet: dict, max_bytes: int) -> bytes | None:
    """Never rewrite a required fact. Check decoded strings and the wire bytes."""
    try:
        redactor = _redactor()

        raw = json.dumps(packet, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        payload = raw.encode("utf-8")
        if len(payload) > max_bytes or redactor.redact_text(raw) != raw:
            return None
        # Convert tuples to their wire representation before walking the strings.
        decoded = decode_reply(raw)
        return payload if redactor.redact_strings(decoded) == decoded else None
    except (ImportError, ValueError, TypeError, RecursionError):
        return None


def project_adjudication(
    subject: AdjudicationSubject,
    excerpts: Iterable[NeutralExcerpt],
    *,
    required_ids: Iterable[str],
    source_coverage_verified: bool,
    safe_disclosure_verified: bool,
    max_bytes: int,
) -> AdjudicationPacket | None:
    """Project only allowlisted facts and the complete supplied evidence union.

    The caller must independently establish coverage, provenance and disclosure
    authority, including for the rubric and all freeform facts. Missing proof,
    changed bytes, required redaction and oversize packets hold.
    """
    if (
        source_coverage_verified is not True
        or safe_disclosure_verified is not True
        or type(max_bytes) is not int
        or not 0 < max_bytes <= 65536
    ):
        return None

    fields = {
        "requirement": subject.requirement, "trigger": subject.trigger,
        "expected": subject.expected, "actual": subject.actual, "rubric": subject.rubric,
    }
    if (
        any(not _present(value) for value in fields.values())
        or not isinstance(subject.exclusions, tuple)
        or any(not _present(value) for value in subject.exclusions)
    ):
        return None

    evidence = _project_excerpts(excerpts, required_ids)
    if evidence is None:
        return None
    packet = {"mode": "adjudicate", **fields, "exclusions": subject.exclusions, "evidence": evidence}
    payload = _safe_payload(packet, max_bytes)
    if payload is None:
        return None
    return AdjudicationPacket(payload, sha256(payload).hexdigest())


@dataclass(frozen=True)
class ConvergenceSubject:
    """Preverified snapshot counters and neutral scope and budget facts."""

    objective: str
    exclusions: tuple[str, ...]
    review_target: int
    current_round: int
    prior_rounds: int
    remaining_review_slots: int
    remaining_budget: str
    stop_needs_independent_recheck: bool
    downstream_dependencies: tuple[str, ...]
    incremental_cost_estimate: str | None = None


@dataclass(frozen=True)
class AdvisoryHistory:
    """Observable closure or regression, without assessor identities."""

    finding_id: str
    impact: tuple[Impact, ...]
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class EligibleAdvisory(AdvisoryHistory):
    proposed_fix: str
    change_surface: str
    verification_burden: str


@dataclass(frozen=True)
class ConvergencePacket:
    payload: bytes
    digest: str


def project_convergence(
    subject: ConvergenceSubject,
    advisories: Iterable[EligibleAdvisory],
    excerpts: Iterable[NeutralExcerpt],
    *,
    eligible_ids: Iterable[str],
    verified_closures: Iterable[AdvisoryHistory],
    closure_ids: Iterable[str],
    observed_regressions: Iterable[AdvisoryHistory],
    regression_ids: Iterable[str],
    snapshot_verified: bool,
    eligible_slate_verified: bool,
    safe_disclosure_verified: bool,
    max_bytes: int,
) -> ConvergencePacket | None:
    """Project the entire preverified eligible advisory set for one decision.

    The caller owns all eligibility, consent, redaction and scope checks. This
    projector enforces exact membership, bindings and safe shape, not truth.
    Unknown estimates are allowed; missing budget, proof or authority is not.
    """
    if (
        snapshot_verified is not True
        or eligible_slate_verified is not True
        or safe_disclosure_verified is not True
        or type(max_bytes) is not int
        or not 0 < max_bytes <= 65536
        or not _present(subject.objective)
        or not _present(subject.remaining_budget)
        or (subject.incremental_cost_estimate is not None and not _present(subject.incremental_cost_estimate))
        or type(subject.stop_needs_independent_recheck) is not bool
        or any(type(value) is not int or value < 1 for value in (
            subject.review_target, subject.current_round, subject.remaining_review_slots,
        ))
        or type(subject.prior_rounds) is not int
        or subject.prior_rounds < 0
        or subject.prior_rounds >= subject.current_round
        or any(not isinstance(group, tuple) or any(not _present(item) for item in group)
               for group in (subject.exclusions, subject.downstream_dependencies))
    ):
        return None

    eligible, expected_closures, expected_regressions = map(tuple, (eligible_ids, closure_ids, regression_ids))
    if not eligible or any(
        any(not _neutral_id(value, "F") for value in group) or len(group) != len(set(group))
        for group in (eligible, expected_closures, expected_regressions)
    ):
        return None
    evidence_ids = set()

    def group_rows(rows, expected_ids, *, selection=False):
        by_id = {}
        for row in rows:
            if (
                not _neutral_id(row.finding_id, "F")
                or row.finding_id in by_id
                or not isinstance(row.impact, tuple)
                or not 1 <= len(row.impact) <= 2
                or any(value not in ("Low", "Medium") for value in row.impact)
                or len(row.impact) != len(set(row.impact))
                or not isinstance(row.evidence_ids, tuple)
                or not row.evidence_ids
                or any(not _neutral_id(value, "E") for value in row.evidence_ids)
                or len(row.evidence_ids) != len(set(row.evidence_ids))
            ):
                return None
            item = {
                "id": row.finding_id,
                "impact": sorted(row.impact, key=_IMPACT.__getitem__),
                "evidence_ids": sorted(row.evidence_ids),
            }
            if selection:
                if not isinstance(row, EligibleAdvisory):
                    return None
                details = {
                    "proposed_fix": row.proposed_fix, "change_surface": row.change_surface,
                    "verification_burden": row.verification_burden,
                }
                if any(not _present(value) for value in details.values()):
                    return None
                item.update(details)
            evidence_ids.update(row.evidence_ids)
            by_id[row.finding_id] = item
        if by_id.keys() != set(expected_ids):
            return None
        return [by_id[finding_id] for finding_id in sorted(by_id)]

    slate = group_rows(advisories, eligible, selection=True)
    closures = group_rows(verified_closures, expected_closures)
    regressions = group_rows(observed_regressions, expected_regressions)
    if slate is None or closures is None or regressions is None:
        return None
    evidence = _project_excerpts(excerpts, sorted(evidence_ids))
    if evidence is None:
        return None
    packet = {
        "mode": "convergence", "objective": subject.objective,
        "exclusions": subject.exclusions, "review_target": subject.review_target,
        "current_round": subject.current_round, "prior_rounds": subject.prior_rounds,
        "remaining_review_slots": subject.remaining_review_slots,
        "remaining_budget": subject.remaining_budget,
        "stop_needs_independent_recheck": subject.stop_needs_independent_recheck,
        "downstream_dependencies": subject.downstream_dependencies,
        "incremental_cost_estimate": subject.incremental_cost_estimate,
        "advisories": slate, "verified_closures": closures, "observed_regressions": regressions,
        "evidence": evidence,
    }
    payload = _safe_payload(packet, max_bytes)
    if payload is None:
        return None
    return ConvergencePacket(payload, sha256(payload).hexdigest())


@dataclass(frozen=True)
class SlateFinding:
    """Caller-verified same-defect identity and proposed ratings for this snapshot."""

    finding_id: str
    ratings: tuple[FindingSeverity, ...]
    verification_possible: bool = True
    unchanged_failed_remedy: bool = False
    prior_unclosed: Literal["High", "Critical"] | None = None
    validity_disputed: bool = False


@dataclass(frozen=True)
class SlateState:
    findings: tuple[SlateFinding, ...]
    preference: RefereePreference
    preflight_verified: bool
    before_target: bool
    review_slot: bool
    approvals_verified: bool
    explicit_minimum: Literal["High", "Critical"] | None
    discretionary_progress: Progress


@dataclass(frozen=True)
class SlatePlan:
    action: Literal[
        "hold", "legacy", "mandatory", "adjudicate", "convergence", "check_approval",
        "advisory-fold", "independent-recheck",
    ]
    required: tuple[str, ...] = ()
    blocked_required: tuple[str, ...] = ()
    advisory: tuple[str, ...] = ()
    deferred: tuple[str, ...] = ()
    advisory_ranges: tuple[tuple[str, tuple[Impact, ...]], ...] = ()
    dispute_id: str | None = None
    reason: str | None = None
    unprovable_required: tuple[str, ...] = ()
    # Candidate work for a caller to validate independently; informational on hold.
    independent_required: tuple[str, ...] = ()


def _branches(state: SlateState, row: SlateFinding) -> set[str]:
    """All materially different dispositions of one ID under the shared limits."""
    def branch(severity):
        gate = finding_gate(
            severity, evidence_verified=True, before_target=state.before_target,
            review_slot=state.review_slot, explicit_minimum=state.explicit_minimum,
            prior_unclosed=row.prior_unclosed,
        )
        if not row.verification_possible or row.unchanged_failed_remedy:
            return "unprovable" if gate.required_closure else "advisory-deferred"
        if gate.branch == "advisory-candidate" and state.discretionary_progress != "eligible":
            return "advisory-deferred"
        return gate.branch

    possibilities = {branch(rating) for rating in row.ratings}
    if row.validity_disputed:
        # A refuted new claim leaves any *previous* obligation intact.
        possibilities.add(branch(row.prior_unclosed) if row.prior_unclosed else "refuted")
    return possibilities


def classify_slate(state: SlateState) -> SlatePlan:
    """Choose the first action-changing dispute or a deterministic partition.

    Every change of branch changes the disposition of that ID, even if another
    ID already requires the same edit. The only global exceptions are terminal
    holds and exhausted allowance. Test whether those are unavoidable across
    the other IDs' possible branches, without enumerating combinations.
    """
    if state.preflight_verified is not True:
        return SlatePlan("hold", reason="preflight unverified")
    if not isinstance(state.preference, RefereePreference):
        return SlatePlan("hold", reason="unknown referee preference")
    if state.preference.enabled is False:
        return SlatePlan("legacy")
    if (
        state.preference.enabled is not True
        or state.preference.source not in ("default", "explicit", "recorded")
        or not isinstance(state.findings, tuple)
        or type(state.before_target) is not bool
        or type(state.review_slot) is not bool
        or type(state.approvals_verified) is not bool
        or state.explicit_minimum not in (None, "High", "Critical")
        or state.discretionary_progress not in ("eligible", "stop", "unknown")
    ):
        return SlatePlan("hold", reason="invalid review constraints")
    possibilities = {}
    for row in state.findings:
        if (
            not isinstance(row, SlateFinding)
            or not _neutral_id(row.finding_id, "F")
            or row.finding_id in possibilities
            or not isinstance(row.ratings, tuple)
            or not 1 <= len(row.ratings) <= 4
            or any(value not in ("Critical", "High", "Medium", "Low") for value in row.ratings)
            or len(row.ratings) != len(set(row.ratings))
            or type(row.verification_possible) is not bool
            or type(row.unchanged_failed_remedy) is not bool
            or row.prior_unclosed not in (None, "High", "Critical")
            or type(row.validity_disputed) is not bool
        ):
            return SlatePlan("hold", reason="invalid or duplicate finding")
        possibilities[row.finding_id] = _branches(state, row)

    def fixed(*branches):
        return tuple(sorted(key for key, values in possibilities.items() if values.issubset(branches)))

    required = fixed("required-fix")
    blocked = fixed("required-hold", "unprovable")
    unprovable = fixed("unprovable")
    advisory = fixed("advisory-candidate")
    deferred = fixed("advisory-deferred")
    may_fix = any("required-fix" in values for values in possibilities.values())

    # A hard cap permits only a dispute that could save an already approved
    # handoff. An unprovable obligation blocks the chain at every threshold.
    if unprovable or (blocked and not may_fix) or (not state.review_slot and not state.approvals_verified):
        reason = ("required remedy not verifiable" if unprovable else
                  "required obligation holds" if blocked else "cap with missing approval")
        return SlatePlan(
            "hold", blocked_required=blocked, reason=reason,
            unprovable_required=unprovable, independent_required=required,
            deferred=tuple(sorted(advisory + deferred)),
        )

    for finding_id, alternatives in sorted(possibilities.items()):
        if len(alternatives) <= 1:
            continue
        if not state.review_slot and not alternatives.intersection(("required-hold", "unprovable")):
            # An advisory validity question cannot change handoff at the cap.
            deferred += (finding_id,)
            continue
        return SlatePlan("adjudicate", dispute_id=finding_id, independent_required=required)

    if blocked or (required and not state.before_target):
        deferred += advisory
        advisory = ()
    ranges = tuple(sorted(
        (row.finding_id, ("Low", "Medium")) for row in state.findings
        if row.finding_id in advisory and len(row.ratings) == 2
    ))
    action = "mandatory" if required else "convergence" if advisory else "check_approval"
    return SlatePlan(action, required, blocked, advisory, tuple(sorted(deferred)), ranges)


@dataclass(frozen=True)
class ReplayIntent:
    """Independently retained reservation identity and revalidated current input pins."""

    operation_id: str
    snapshot_digest: str
    packet_digest: str


@dataclass(frozen=True)
class VerifiedSettlement:
    """Observations from external verifier; never inferred from the worker reply."""

    intent: ReplayIntent
    raw_reply: str
    disposition: Literal["accepted", "rejected"]
    authorization_verified: bool
    settlement_verified: bool
    semantic_support_verified: bool
    # This must attest independently checked positive contradiction of every
    # supported material trigger, not just complete packet coverage.
    full_refutation_verified: bool = False


@dataclass(frozen=True)
class OutcomeReplay:
    plan: SlatePlan
    applied_rating: FindingSeverity | None = None
    deferred: tuple[str, ...] = ()
    refuted: tuple[str, ...] = ()
    # Only a binding adjudication advances the round. A stop, fallback, hold
    # or selection is terminal even if unselected eligible findings remain.
    next_state: SlateState | None = None


def _packet_data(state, plan, packet):
    """Reproject the exact allowlisted wire shape, never trusting a bare digest.

    This check complements the host's independent reconstruction from the
    original sources. It cannot establish source coverage or disclosure rights.
    """
    if (not isinstance(packet, (AdjudicationPacket, ConvergencePacket))
            or not isinstance(packet.payload, bytes) or len(packet.payload) > 65536
            or sha256(packet.payload).hexdigest() != packet.digest):
        return None
    try:
        data = decode_reply(packet.payload.decode("utf-8"))
        if data["mode"] != plan.action:
            return None
        excerpts = tuple(
            NeutralExcerpt(item["id"], i, item["excerpt"], sha256(item["excerpt"].encode()).hexdigest())
            for i, item in enumerate(data["evidence"])
        )
        fields = {key: val for key, val in data.items() if key not in ("mode", "evidence")}
        fields["exclusions"] = tuple(fields["exclusions"])
        if plan.action == "adjudicate" and isinstance(packet, AdjudicationPacket):
            rebuilt = project_adjudication(
                AdjudicationSubject(**fields), excerpts, required_ids=tuple(row.evidence_id for row in excerpts),
                source_coverage_verified=True, safe_disclosure_verified=True, max_bytes=65536,
            )
        elif plan.action == "convergence" and isinstance(packet, ConvergencePacket):
            def history(name, row_class):
                return tuple(
                    row_class(item["id"], tuple(item["impact"]), tuple(item["evidence_ids"]),
                              **{k: v for k, v in item.items() if k not in ("id", "impact", "evidence_ids")})
                    for item in fields.pop(name)
                )

            slate = history("advisories", EligibleAdvisory)
            closures = history("verified_closures", AdvisoryHistory)
            regressions = history("observed_regressions", AdvisoryHistory)
            fields["downstream_dependencies"] = tuple(fields["downstream_dependencies"])
            subject = ConvergenceSubject(**fields)
            ratings = {row.finding_id: set(row.ratings) for row in state.findings}
            if ((subject.current_round < subject.review_target) != state.before_target
                    or any(set(row.impact) != ratings[row.finding_id] for row in slate)):
                return None
            rebuilt = project_convergence(
                subject, slate, excerpts, eligible_ids=plan.advisory,
                verified_closures=closures, closure_ids=tuple(row.finding_id for row in closures),
                observed_regressions=regressions, regression_ids=tuple(row.finding_id for row in regressions),
                snapshot_verified=True, eligible_slate_verified=True, safe_disclosure_verified=True,
                max_bytes=65536,
            )
        else:
            return None
        return data if packet == rebuilt else None
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        return None


def packet_matches(state: SlateState, packet: AdjudicationPacket | ConvergencePacket) -> bool:
    """Check the projected packet against the currently permitted call."""
    return _packet_data(state, classify_slate(state), packet) is not None


def _proof_inventory(eligible, proof_ready):
    return (
        isinstance(proof_ready, tuple)
        and all(isinstance(value, str) and value in eligible for value in proof_ready)
        and len(proof_ready) == len(set(proof_ready))
    )


def _selected_ranges(plan, selected):
    return tuple(pair for pair in plan.advisory_ranges if pair[0] in selected)


def screen_mixed(
    plan: SlatePlan, *, proof_ready: tuple[str, ...] = (),
    inseparable: tuple[tuple[str, ...], ...] = (),
) -> SlatePlan:
    """Preserve independent required work while screening optional checks.

    The caller verifies proof assignments, including authorized checks for
    every represented consumer. Linked IDs must either proceed together or
    remain on the same side of the fold.
    """
    if plan.action != "mandatory":
        return plan
    if not _proof_inventory(plan.advisory, proof_ready):
        return SlatePlan("hold", reason="invalid proof inventory", independent_required=plan.required)
    candidates = set(plan.required) | set(proof_ready)
    groups = tuple(set(group) for group in inseparable)
    while True:
        partial = [group for group in groups if group & candidates and not group <= candidates]
        if not partial:
            break
        candidates.difference_update(*partial)
    blocked = set(plan.required) - candidates
    if blocked:
        return SlatePlan(
            "hold", blocked_required=tuple(sorted(blocked.union(plan.blocked_required))),
            independent_required=tuple(sorted(candidates.intersection(plan.required))),
            deferred=tuple(sorted(plan.deferred + plan.advisory)),
            reason="required work inseparable from unavailable check",
        )
    selected = tuple(value for value in plan.advisory if value in candidates)
    return replace(plan, advisory=selected, advisory_ranges=_selected_ranges(plan, selected),
                   deferred=tuple(sorted(set(plan.deferred).union(set(plan.advisory) - candidates))))


def _advisory_outcome(plan, selected, stop_needs_independent_recheck):
    deferred = tuple(sorted(set(plan.deferred).union(set(plan.advisory) - set(selected))))
    if selected:
        action = "advisory-fold"
    else:
        action = "independent-recheck" if stop_needs_independent_recheck else "check_approval"
    return OutcomeReplay(
        SlatePlan(action, advisory=selected, advisory_ranges=_selected_ranges(plan, selected), deferred=deferred),
        deferred=deferred,
    )


def fallback_convergence(
    state: SlateState, *, proof_ready: tuple[str, ...] = (),
    stop_needs_independent_recheck: bool = False,
) -> OutcomeReplay:
    """Apply the original table only after verified rejection or non-submission.

    All proof IDs must come from independent checks against the original
    reports. No part of the rejected worker response is used here.
    """
    plan = classify_slate(state)
    if (plan.action != "convergence" or type(stop_needs_independent_recheck) is not bool
            or not _proof_inventory(plan.advisory, proof_ready)):
        return OutcomeReplay(SlatePlan("hold", reason="fallback not established"))
    selected = tuple(sorted(proof_ready)) if state.before_target else ()
    return _advisory_outcome(plan, selected, stop_needs_independent_recheck)


def replay_outcome(
    state: SlateState,
    reservation: ReplayIntent,
    current_intent: ReplayIntent,
    packet: AdjudicationPacket | ConvergencePacket,
    settlement: VerifiedSettlement | None,
    *,
    already_applied: bool,
    proof_ready: tuple[str, ...] = (),
) -> OutcomeReplay:
    """Replay a verified supported outcome; do not settle jobs or write state.

    The caller must independently revalidate input provenance, current snapshot,
    operation and settlement, semantic relevance, and authorized proof. Rebuild
    the packet from current verified inputs; never trust the worker or its echo.
    Originals remain immutable. This module does not verify receipts itself.
    """
    plan = classify_slate(state)

    def hold(reason):
        return OutcomeReplay(SlatePlan("hold", reason=reason, independent_required=plan.independent_required))

    def is_digest(value):
        return (
            isinstance(value, str) and len(value) == 64
            and all(char in "0123456789abcdef" for char in value)
        )

    if already_applied is not False:
        return hold("prior application or unknown replay state")
    if (
        not isinstance(reservation, ReplayIntent)
        or not _present(reservation.operation_id)
        or not is_digest(reservation.snapshot_digest)
        or not is_digest(reservation.packet_digest)
        or reservation != current_intent
        or not isinstance(packet, (AdjudicationPacket, ConvergencePacket))
        or reservation.packet_digest != packet.digest
    ):
        return hold("stale or inconsistent reservation")
    if (
        not isinstance(settlement, VerifiedSettlement) or settlement.intent != reservation
        or settlement.authorization_verified is not True or settlement.settlement_verified is not True
    ):
        return hold("authorized settlement unavailable")

    packet_obj = _packet_data(state, plan, packet)
    if packet_obj is None:
        return hold("packet does not match permitted call")
    if settlement.disposition == "rejected" and plan.action == "convergence":
        return fallback_convergence(
            state, proof_ready=proof_ready,
            stop_needs_independent_recheck=packet_obj["stop_needs_independent_recheck"],
        )
    if settlement.semantic_support_verified is not True or settlement.disposition != "accepted":
        return hold("accepted authorized settlement unavailable")
    return _apply_reply(state, plan, packet_obj, settlement.raw_reply, proof_ready, settlement.full_refutation_verified)


def _apply_reply(state, plan, packet_obj, raw_reply, proof_ready, full_refutation_verified):
    """Pure policy partition. Only replay_outcome can consume a verified settlement."""
    def hold(reason):
        return OutcomeReplay(SlatePlan("hold", reason=reason, independent_required=plan.independent_required))

    try:
        redactor = _redactor()

        if (not isinstance(raw_reply, str) or len(raw_reply.encode("utf-8")) > 65536
                or redactor.redact_text(raw_reply) != raw_reply):
            return hold("unsafe or oversized reply")
        # Walk decoded strings only after the shallow reply shape is validated.
        allowed = ([anchor["id"] for anchor in packet_obj["evidence"]]
                   if plan.action == "adjudicate" else plan.advisory)
        reply = validate_reply(plan.action, raw_reply, allowed)
        # Reject escaped masking markers as well as invalid UTF-8 evidence.
        decoded = json.dumps(reply, ensure_ascii=False).encode("utf-8")
        if redactor.MASK.encode() in decoded or redactor.redact_strings(reply) != reply:
            return hold("unsafe or oversized reply")
    except (ImportError, ReplyError, UnicodeError, KeyError, TypeError, RecursionError):
        return hold("malformed packet or reply")

    if plan.action == "adjudicate":
        if reply["decision"] == "inconclusive":
            return hold("inconclusive ruling")
        disputed = next(row for row in state.findings if row.finding_id == plan.dispute_id)
        refuted = ()
        rating = reply.get("severity")
        if reply["decision"] == "refuted":
            if full_refutation_verified is not True:
                return hold("complete refutation proof unavailable")
            if disputed.prior_unclosed is None:
                refuted = (plan.dispute_id,)
            else:
                # A new allegation was disproved. Prior closure remains due.
                rating = disputed.prior_unclosed
        updated = tuple(
            replace(row, ratings=(rating,), validity_disputed=False)
            if row.finding_id == plan.dispute_id else row
            for row in state.findings if row.finding_id not in refuted
        )
        next_state = replace(state, findings=updated)
        return OutcomeReplay(
            classify_slate(next_state), applied_rating=reply.get("severity"),
            refuted=refuted, next_state=next_state,
        )

    if not _proof_inventory(plan.advisory, proof_ready):
        return hold("invalid proof inventory")
    screened = partition_proof((), reply["ids"], proof_ready, convergence=True)
    return _advisory_outcome(plan, screened.optional, packet_obj["stop_needs_independent_recheck"])


def run_pinned_round(
    *, root, operation_id, round_id, report_pins, preflight, select_route,
    transport, verify_settlement,
) -> OutcomeReplay:
    """Internal adapter; no registered transport or public attestation inputs.

    The host must supply a private existing operation, the persisted canonical
    round id, and accepted-reader report pins from the verified workflow.
    Its preflight must project the packet from those exact original bytes and
    validate all other round pins. Its route and settlement adapters must
    provide independent observations, never assertions parsed from worker data.
    Only the reservation is durable here. An interrupted or repeated attempt
    holds, including if a completion was observed but not applied by Polish.
    """
    from dataclasses import asdict
    from hashlib import sha256

    from .session_store.fsio import atomic_write_json, exclusive_lock, read_json
    from .session_store.paths import operation_path
    from .session_store.review_snapshot import read_verified, require_sha256

    def hold(reason):
        return OutcomeReplay(SlatePlan("hold", reason=reason))

    try:
        require_sha256(round_id)
        if not report_pins or transport is None:
            return hold("originals or registered runner unavailable")
        operation = operation_path(root, operation_id)
        if operation.resolve(strict=True) != operation or not operation.is_dir():
            return hold("private operation unavailable")
        lock = operation / ("referee-" + round_id + ".lock")
        journal = operation / ("referee-" + round_id + ".json")
        if lock.is_symlink():
            return hold("invalid attempt lock")

        def evaluate():
            originals = tuple(read_verified(root, locator, pin) for locator, pin in report_pins)
            return preflight(originals)

        with exclusive_lock(lock, blocking=False) as acquired:
            if not acquired or journal.exists() or journal.is_symlink():
                return hold("previous or concurrent referee attempt")
            state, packet, snapshot_digest = evaluate()
            plan = classify_slate(state)
            if plan.action not in ("adjudicate", "convergence"):
                return OutcomeReplay(plan)
            packet_type = AdjudicationPacket if plan.action == "adjudicate" else ConvergencePacket
            if not isinstance(packet, packet_type) or sha256(packet.payload).hexdigest() != packet.digest:
                return hold("invalid packet")
            require_sha256(snapshot_digest)
            if select_route(state.preference, plan.action) != "candidate":
                return hold("referee route not qualified")
            intent = ReplayIntent(round_id, snapshot_digest, packet.digest)
            record = asdict(intent)
            atomic_write_json(journal, record, durable=True)
            if read_json(journal) != record or evaluate() != (state, packet, snapshot_digest):
                return hold("reservation or inputs changed")
            if select_route(state.preference, plan.action) != "candidate":
                return hold("referee route changed")
            observed = transport(intent, packet.payload)
            if read_json(journal) != record or evaluate() != (state, packet, snapshot_digest):
                return hold("reservation or inputs changed after dispatch")
            settlement, proof_ready = verify_settlement(intent, observed)
            if read_json(journal) != record or evaluate() != (state, packet, snapshot_digest):
                return hold("reservation or inputs changed during settlement verification")
            return replay_outcome(
                state, intent, intent, packet, settlement, already_applied=False, proof_ready=proof_ready,
            )
    except (OSError, ValueError, TypeError, RuntimeError):
        return hold("referee attempt unavailable or uncertain")


@dataclass(frozen=True)
class PrivateReviewRound:
    """Owner-scoped custody data, not reviewer completion or route authority."""

    operation_id: str
    round_id: str
    snapshot_digest: str
    report_pins: tuple
    slice_id: str
    round_number: int


def read_private_review_round(store, *, owner, host, scope, manifest, digest):
    """Read a pinned v1 manifest and its originals from the current owner's artifacts."""
    import json
    from hashlib import sha256
    from pathlib import Path, PurePosixPath

    from .session_store.continuity import canonical_scope, selected_artifact
    from .session_store.paths import validate_operation_id
    from .session_store.review_snapshot import read_verified, require_sha256

    root = store.root.resolve(strict=True)

    def custody_path(path):
        selected = selected_artifact(
            store, current_sid=owner, host=host, scope=scope, from_session=owner, path=path, private_owner_only=True,
        )
        if selected.status != "found" or selected.artifact_path != path:
            raise ValueError("current owner artifact unavailable")
        return path.relative_to(root)

    manifest_path = custody_path(Path(manifest))
    raw = read_verified(root, manifest_path, digest)
    if len(raw) > 65536:
        raise ValueError("round manifest too large")
    obj = decode_reply(raw.decode("utf-8"))
    if set(obj) != {"version", "scope", "operation", "slice", "round", "snapshot", "reports"}:
        raise ValueError("unknown round manifest fields")
    if type(obj["version"]) is not int or obj["version"] != 1 or obj["scope"] != canonical_scope(scope):
        raise ValueError("round manifest version or scope mismatch")
    operation = validate_operation_id(obj["operation"])
    require_sha256(obj["slice"])
    require_sha256(obj["snapshot"])
    if type(obj["round"]) is not int or not 1 <= obj["round"] <= 10000:
        raise ValueError("invalid review round")
    reports = obj["reports"]
    if not isinstance(reports, list) or not 1 <= len(reports) <= 32:
        raise ValueError("invalid report count")
    pins = {}
    total_bytes = 0
    for row in reports:
        if not isinstance(row, dict) or set(row) != {"name", "sha256"} or not isinstance(row["name"], str):
            raise ValueError("invalid accepted report")
        name = PurePosixPath(row["name"])
        if name.is_absolute() or ".." in name.parts or name.as_posix() != row["name"] or not name.parts:
            raise ValueError("unsafe accepted report locator")
        relative = custody_path(Path(manifest).parent.joinpath(*name.parts))
        if relative in pins or relative == manifest_path:
            raise ValueError("duplicate report locator")
        total_bytes += len(read_verified(root, relative, row["sha256"]))
        if total_bytes > 8 * 1024 * 1024:
            raise ValueError("accepted originals exceed round input limit")
        pins[relative] = row["sha256"]

    # Transfer of private custody on resume must not reset the attempt.
    # Likewise, changed snapshot/report bytes must not mint a new attempt.
    identity = (operation, obj["slice"], obj["round"])
    round_id = sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return PrivateReviewRound(
        operation, round_id, obj["snapshot"], tuple(sorted(pins.items())), obj["slice"], obj["round"],
    )


def run_private_review_round(store, *, owner, host, scope, manifest, digest,
                             preflight, select_route, transport, verify_settlement):
    """Compose trusted host checks with the same read-only manifest reader as the CLI."""
    def reopen():
        return read_private_review_round(
            store, owner=owner, host=host, scope=scope, manifest=manifest, digest=digest,
        )

    try:
        binding = reopen()
    except (OSError, ValueError, TypeError, RuntimeError):
        return OutcomeReplay(SlatePlan("hold", reason="private round custody unavailable"))

    def validate(originals):
        if reopen() != binding:
            raise ValueError("round custody changed")
        state, packet, snapshot_digest = preflight(binding, originals)
        if snapshot_digest != binding.snapshot_digest:
            raise ValueError("review snapshot mismatch")
        return state, packet, snapshot_digest

    return run_pinned_round(
        root=store.root.resolve(strict=True), operation_id=binding.operation_id,
        round_id=binding.round_id, report_pins=binding.report_pins, preflight=validate,
        select_route=select_route, transport=transport, verify_settlement=verify_settlement,
    )


_MODEL_ROUTES = {"adjudicate": ("fable", "high"), "convergence": ("sonnet", "medium")}


def route_model_matches(mode, model, effort):
    family, expected = _MODEL_ROUTES.get(mode, (None, None))
    return bool(family and effort == expected and isinstance(model, str)
                and re.fullmatch(rf"claude-{family}-[0-9][a-z0-9.-]*", model)
                and not model.endswith("-latest"))


def read_referee_input(root, relative):
    path = root / relative
    if not path.is_file() or path.resolve() != root.resolve() / relative:
        raise ValueError("missing or indirect referee input")
    return path.read_bytes()


def load_referee_routes(root):
    """One installed matrix for both promotion and the use-time selector."""
    manifest = decode_reply(read_referee_input(root, "lib/claudna/referee_routes.json").decode())
    if (manifest.keys() != {"schema", "enabled", "pairs"} or manifest["schema"] != "claudna.referee-routes/1"
            or type(manifest["enabled"]) is not bool or not isinstance(manifest["pairs"], list)):
        raise ValueError("invalid referee routes schema")
    if not manifest["enabled"]:
        if manifest["pairs"]:
            raise ValueError("disabled inventory must be empty")
        return {}
    matrix = {}
    fields = set("mode route host runtime method model effort parent_version native_sha256 capabilities_sha256".split())
    for pair in manifest["pairs"]:
        if (not isinstance(pair, dict) or pair.keys() != fields
                or not all(isinstance(v, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,127}", v)
                           for v in pair.values())
                or pair["host"] != "codex" or pair["method"] != "claude-cli"
                or not route_model_matches(pair["mode"], pair["model"], pair["effort"])
                or not all(re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", pair[k]) for k in ("runtime", "parent_version"))
                or not all(re.fullmatch("[0-9a-f]{64}", pair[k]) for k in ("native_sha256", "capabilities_sha256"))):
            raise ValueError("invalid referee route")
        key = pair["mode"], pair["route"]
        if key in matrix:
            raise ValueError("duplicate route")
        matrix[key] = pair
    if {mode for mode, _ in matrix} != _MODEL_ROUTES.keys():
        raise ValueError("both referee modes require approved routes")
    return matrix


def behavior_digest(pair, files):
    payload = json.dumps({"pair": pair, "files": files}, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(payload.encode("ascii")).hexdigest()


def installed_route_matches(root, pair, identity, approved, approval_sha256):
    """Require separately retrieved approval pins, exact installed evidence and live identity.

    The trusted host independently supplies the reviewed scores and approval
    digest. This check cannot establish their authority from package bytes.
    """
    matrix = load_referee_routes(root)
    if pair not in matrix or matrix[pair] != identity or matrix.keys() != approved.keys():
        return False
    raw = read_referee_input(root, "tests/fixtures/referee/approval.json")
    if sha256(raw).hexdigest() != approval_sha256:
        return False
    record = decode_reply(raw.decode())
    if (record.get("schema") != "claudna.referee-approval/1"
            or record.get("matrix_sha256") != sha256(
                read_referee_input(root, "lib/claudna/referee_routes.json")).hexdigest()
            or record.get("qualification_sha256") != sha256(
                read_referee_input(root, "tests/fixtures/referee/qualification.json")).hexdigest()):
        return False
    groups = record["groups"]
    if not isinstance(groups, list) or len(groups) != len(matrix):
        return False
    inventories = {mode: referee_inputs(root, mode) for mode in _MODEL_ROUTES}
    for key, entry in matrix.items():
        pins = approved[key]
        if (behavior_digest(entry, inventories[key[0]]) != pins.behavior_digest
                or dict(mode=key[0], route=key[1], behavior_digest=pins.behavior_digest,
                        reviewed_group_digest=pins.reviewed_group_digest) not in groups):
            return False
    return True


def referee_inputs(root, mode: str) -> dict[str, str]:
    """Pin the shared implementation and just this mode's evaluation inputs.

    An isolated clean candidate supplies the trusted root. The approved route
    entry is bound separately, so replacing a sibling group cannot rewrite a
    score. No output, approval, catalog totals or global version in this hash.
    """
    from hashlib import sha256
    from pathlib import Path

    if mode not in ("adjudicate", "convergence"):
        raise ValueError("unknown referee mode")
    root = Path(root).resolve(strict=True)
    runtime = root / "lib/claudna"
    paths = {
        "lib/claudna/" + name for name in (
            "referee.py", "referee_workflow.py", "referee_dispatch.py", "redact.py",
            "delegation.py", "session_store/cli.py", "session_store/store.py",
            "session_store/continuity.py", "session_store/review_snapshot.py",
        )
    }
    paths.update((
        "skills/review-work/referee.md", "skills/review-work/severity-categories.md",
        "skills/review-work/SKILL.md", "skills/review-work/multi-pr.md",
        "skills/polish/SKILL.md", "skills/deliver/SKILL.md",
        "skills/_shared/contracts/referee-handoff.md", "skills/_shared/contracts/polish-result.md",
        "skills/_shared/workflow-continuity.md", "skills/delegate/native-clis.md",
        "skills/_shared/codex-tools.md", "skills/delegate/SKILL.md",
        "scripts/referee_eval.py", "scripts/redact.py", "scripts/delegate.py",
        f"tests/fixtures/referee/{mode}/cases.json", f"tests/fixtures/referee/{mode}/expected.json",
    ))
    # Conservative closure over loaded runtime helpers, including package entrypoints.
    for path in runtime.rglob("*"):
        if path.is_symlink():
            raise ValueError("aliased referee input")
        if path.suffix == ".py":
            paths.add(path.relative_to(root).as_posix())
    inventory = {}
    for relative in sorted(paths):
        path = root / relative
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("invalid referee input")
        inventory[relative] = sha256(path.read_bytes()).hexdigest()
    return inventory


def _array(value):
    if not isinstance(value, list):
        raise ValueError("array required")
    return tuple(value)


def _project_request(plan, projection):
    """Rebuild from indexed facts. Never accept a serialized packet as input."""
    if not isinstance(projection, dict) or not isinstance(projection["subject"], dict):
        raise ValueError("invalid projection")
    fields = projection.copy()
    subject = fields.pop("subject").copy()
    subject["exclusions"] = _array(subject["exclusions"])
    excerpts = tuple(NeutralExcerpt(**row) for row in _array(fields.pop("excerpts")))
    required = _array(fields.pop("required_ids"))
    if _project_excerpts(excerpts, required) is None:
        raise ValueError("incomplete evidence")
    if plan.action == "adjudicate" and fields == {"finding_id": plan.dispute_id}:
        return project_adjudication(
            AdjudicationSubject(**subject), excerpts, required_ids=required, source_coverage_verified=True,
            safe_disclosure_verified=True, max_bytes=65536,
        )
    if plan.action != "convergence" or fields.keys() != {"advisories", "closures", "regressions"}:
        raise ValueError("unexpected projection")
    subject["downstream_dependencies"] = _array(subject["downstream_dependencies"])

    def history(name, cls=AdvisoryHistory):
        return tuple(cls(**dict(item, impact=_array(item["impact"]), evidence_ids=_array(item["evidence_ids"])))
                     for item in _array(fields[name]))

    closed, regressions = history("closures"), history("regressions")
    return project_convergence(
        ConvergenceSubject(**subject), history("advisories", EligibleAdvisory), excerpts,
        eligible_ids=plan.advisory, verified_closures=closed, closure_ids=tuple(row.finding_id for row in closed),
        observed_regressions=regressions, regression_ids=tuple(row.finding_id for row in regressions),
        snapshot_verified=True, eligible_slate_verified=True, safe_disclosure_verified=True, max_bytes=65536,
    )


def _policy_request(request):
    from dataclasses import asdict

    apply = request.get("op") == "apply"
    expected = {"op", "state", "packet_sha256", "reply"} if apply else {"op", "state"}
    if request.keys() != expected or request["op"] not in ("classify", "apply"):
        raise ValueError("invalid operation")
    data = request["state"].copy()
    verdicts = _array(data.pop("verdicts"))
    if not verdicts or any(v not in ("APPROVE", "REQUEST_CHANGES") for v in verdicts):
        raise ValueError("incomplete verdicts")
    projection = data.pop("projection", None)
    ready = _array(data.pop("proof_ready", []))
    contradictions = _array(data.pop("refutation_checks", []))
    data["findings"] = tuple(SlateFinding(**dict(item, ratings=_array(item["ratings"])))
                             for item in _array(data["findings"]))
    data["preference"] = RefereePreference(**data["preference"])
    state = SlateState(**data, approvals_verified=all(v == "APPROVE" for v in verdicts))
    plan = classify_slate(state)
    if plan.action not in ("adjudicate", "convergence"):
        if apply or projection is not None:
            raise ValueError("no permitted question")
        return {"policy": asdict(plan)}
    packet = _project_request(plan, projection)
    body = _packet_data(state, plan, packet)
    if body is None or (plan.action == "convergence"
                        and body["stop_needs_independent_recheck"] == state.approvals_verified):
        raise ValueError("inconsistent packet")
    if not apply:
        return {"policy": asdict(plan), "packet": body, "packet_sha256": packet.digest}
    if packet.digest != request["packet_sha256"]:
        raise ValueError("changed packet")
    reply = request["reply"]
    raw = reply if isinstance(reply, str) else json.dumps(reply, separators=(",", ":"), allow_nan=False)
    # Only established, individually checked counterevidence IDs can supply
    # coverage. The parent still has to verify their relevance and completeness.
    cited = decode_reply(raw).get("evidence", [])
    refuted = bool(contradictions) and all(check in cited for check in contradictions)
    result = _apply_reply(state, plan, body, raw, ready, refuted)
    return {"policy": asdict(result.plan), "rating": result.applied_rating, "refuted": result.refuted}


def main() -> int:
    """One offline calculation, without dispatch, job authority or a verdict."""
    import sys

    try:
        raw = sys.stdin.buffer.read(65537)
        if len(raw) > 65536 or len(sys.argv) != 1:
            raise ValueError("invalid policy request")
        result = _policy_request(decode_reply(raw.decode()))
        payload = _safe_payload(result, 65536)
        if payload is None:
            raise ValueError("unsafe policy output")
        sys.stdout.buffer.write(payload + b"\n")
        return 0
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, ImportError, OSError):
        print('{"error":"invalid policy input"}')
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
