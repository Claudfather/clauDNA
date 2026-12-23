"""Polish owns the decision. The native host supplies one fresh worker and its completed wait."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from . import referee as policy
from .redact import redact_strings, redact_text
from .session_store.fsio import atomic_write_json, exclusive_lock, read_json
from .session_store.paths import operation_path
from .session_store.review_snapshot import read_verified, receipt_matches, require_sha256, sha256


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


@dataclass(frozen=True)
class ReviewWait:
    """The independent wait observer's result, never fields from the report itself."""

    assignment: str
    snapshot: str
    report: str
    receipt: str
    model: str
    verdict: str
    worker_pin: str
    completion_pin: str

    @classmethod
    def from_receipt(cls, *, assignment, acceptance, acceptance_digest, wait, snapshot, plan, base,
                     report, model, verdict):
        """Bind the parent's accepted-reader bytes to a separately observed wait.

        The parent verifies origin, scope, model identity and verdict against the
        full report before calling. Acceptance means receipt of the review only.
        """
        completion = sha256(wait)
        receipt_matches(acceptance, acceptance_digest, snapshot=snapshot, plan=plan, wait=completion, base=base)
        record = policy.decode_reply(acceptance.decode())
        if not wait or not report or not record["spawn_id"].strip() or (
            record.get("assignment"), record.get("report_sha256"), record.get("reviewer_model"),
            record.get("review_verdict"),
        ) != (assignment, sha256(report), model, verdict):
            raise ValueError("independent review binding mismatch")
        # receipt_matches binds the native spawn ID to its completed wait ID.
        # Neither identity depends on the parent's assignment or acceptance text.
        worker = _digest([record["host"], record["spawn_id"]])
        return cls(assignment, snapshot, sha256(report), acceptance_digest, model, verdict, worker, completion)


@dataclass(frozen=True)
class Slice:
    # identity pins repository and original slice, including across custody transfer.
    identity: str
    preference: policy.RefereePreference
    review_target: int
    used: int
    limit: int | None
    explicit_minimum: str | None
    # Routes already permitted for billing, disclosure, transport, pins and custody.
    routes: frozenset[str]
    allow_same_model: bool = False
    # Only a new slice with verified inherited review settings can opt in.
    inherited_defaults: bool = False
    verdict_recheck_allowed: bool = True


@dataclass(frozen=True)
class RoundEvidence:
    """Reconstructed by the coordinator from verified assignments and current pins."""

    assignments: tuple[str, ...]
    waits: tuple[ReviewWait, ...]
    slices: tuple[Slice, ...]
    state: policy.SlateState
    # Stable defect ID -> digest of requirement and complete material evidence.
    facts: tuple[tuple[str, str], ...]
    rubric: str
    # Pin the private coordinator assessments, original perspectives and remedies.
    assessments: str
    coordinator_models: tuple[str, ...]
    rechecked: bool = False
    progress_pin: str | None = None
    # Independently retained digest of the no-fold disposition that requested
    # a single unchanged-input Sol recheck, separate from the new verdict.
    recheck_of: str | None = None

    @property
    def recheck_allowed(self) -> bool:
        return all(member.verdict_recheck_allowed is True for member in self.slices)


@dataclass(frozen=True)
class Observation:
    """From the coordinator's native spawn and completed wait, never from model text."""

    settlement: policy.VerifiedSettlement
    receipt_digest: str
    proof_ready: tuple[str, ...]
    worker_id: str
    completed_wait_id: str
    model: str
    assignment_digest: str

    def matches(self, intent, reservation):
        return (isinstance(self.worker_id, str) and bool(self.worker_id.strip())
                and self.worker_id == self.completed_wait_id and self.model == reservation["model"]
                and self.assignment_digest == reservation["assignment"]
                and self.settlement.intent == intent and self.settlement.authorization_verified is True
                and self.settlement.settlement_verified is True
                and self.settlement.disposition in ("accepted", "rejected"))


@dataclass(frozen=True)
class Route:
    """The native host's observed model and approved worker configuration."""

    name: str
    model: str
    capability_digest: str
    approved: dict
    observed: dict
    identity: dict | None = None
    approval_sha256: str | None = None


def joint_state(evidence, binding):
    """Require a bijection between assignments, independent waits and accepted files."""
    waits, members = evidence.waits, evidence.slices
    assigned = sorted(evidence.assignments)
    if (
        not assigned or not all(assigned) or len(set(assigned)) != len(assigned)
        or sorted(w.assignment for w in waits) != assigned
        or len({w.receipt for w in waits}) != len(waits)
        or len({w.worker_pin for w in waits}) != len(waits)
        or len({w.completion_pin for w in waits}) != len(waits)
        or sorted(w.report for w in waits) != sorted(pin for _, pin in binding.report_pins)
        or any(w.snapshot != binding.snapshot_digest or w.verdict not in ("APPROVE", "REQUEST_CHANGES")
               for w in waits)
        or not members or len({m.identity for m in members}) != len(members)
        or not any(m.identity == binding.slice_id and m.used == binding.round_number for m in members)
        or type(evidence.rechecked) is not bool
    ):
        raise ValueError("missing or stale independent review")
    for pin in (evidence.rubric, evidence.assessments):
        require_sha256(pin)
    for wait in waits:
        require_sha256(wait.receipt)
        require_sha256(wait.worker_pin)
        require_sha256(wait.completion_pin)
    for member in members:
        require_sha256(member.identity)
        if (type(member.used) is not int or member.used < 1
                or type(member.review_target) is not int or member.review_target < 1
                or (member.limit is not None and (type(member.limit) is not int or member.limit < 1))
                or member.explicit_minimum not in (None, "High", "Critical")
                or type(member.verdict_recheck_allowed) is not bool
                or type(member.preference.enabled) is not bool or type(member.allow_same_model) is not bool):
            raise ValueError("incomplete settings provenance")
    if sorted(k for k, _ in evidence.facts) != sorted(row.finding_id for row in evidence.state.findings):
        raise ValueError("missing evidence identity")
    for _, pin in evidence.facts:
        require_sha256(pin)
    # Replay the original question even if charging the verdict-only recheck
    # reached the target or cap. The reservation verifies the actual counts.
    if evidence.rechecked:
        if not evidence.recheck_allowed or any(m.used < 2 for m in members):
            raise ValueError("unpermitted or uncharged recheck")
        members = tuple(replace(m, used=m.used - 1) for m in members)
    thresholds = [m.explicit_minimum for m in members if m.used >= m.review_target]
    threshold = "Critical" if "Critical" in thresholds else "High" if "High" in thresholds else None
    preference = evidence.state.preference
    if not all(m.preference.enabled for m in members):
        preference = policy.RefereePreference(False, "recorded")
    return replace(
        evidence.state, preference=preference,
        approvals_verified=all(w.verdict == "APPROVE" for w in waits),
        review_slot=all(m.limit is None or m.used < m.limit for m in members),
        before_target=not thresholds, explicit_minimum=threshold,
        first_round_defaults=not evidence.rechecked and all(
            m.inherited_defaults is True and m.used == m.review_target == 1 and m.explicit_minimum is None
            for m in members
        ),
    )


def case_key(evidence, plan):
    """Do not use transient labels, round counters, PR heads, route or coordinator."""
    ids = (plan.dispute_id,) if plan.action == "adjudicate" else plan.advisory
    facts = dict(evidence.facts)
    parts = [sorted(m.identity for m in evidence.slices), evidence.rubric, plan.action,
             sorted((finding, facts[finding]) for finding in ids)]
    if plan.action == "convergence":
        if evidence.progress_pin is not None:
            require_sha256(evidence.progress_pin)
        parts.extend([evidence.progress_pin, evidence.state.discretionary_progress])
    return _digest(parts)


def _installed(mode, route):
    identity = route.identity
    return (isinstance(identity, dict) and identity.get("model") == route.model
            and identity.get("capabilities_sha256") == route.capability_digest
            and policy.installed_route_matches(Path(__file__).resolve().parents[2], (mode, route.name),
                                               identity, route.approved, route.approval_sha256))


def _eligible(evidence, state, mode, route, native_host):
    if (not isinstance(route, Route) or not route.name or not route.model or not route.model.strip()
            or not isinstance(route.identity, dict) or route.identity.get("host") != native_host):
        return False
    require_sha256(route.capability_digest)
    models = (*evidence.coordinator_models, *(w.model for w in evidence.waits))
    distinct = bool(evidence.coordinator_models) and all(
        isinstance(model, str) and model.strip() and model != route.model for model in models
    )
    pair = mode, route.name
    return policy.select_referee_candidate(
        state.preference, pair, approved=route.approved, observed=route.observed,
        route_authorized=all(route.name in m.routes for m in evidence.slices),
        current_route_verified=_installed(mode, route), distinct_adjudicator_verified=distinct,
        scoped_same_model_consent=all(m.allow_same_model for m in evidence.slices),
    ) == "candidate"


def _hold(reason):
    return policy.OutcomeReplay(policy.SlatePlan("hold", reason=reason))


def _record(path, record):
    # The private carrier stores pins and the disposition. The verified original
    # reports, wait, ruling and proof stay in their own scoped artifacts.
    encoded = json.dumps(record, sort_keys=True, allow_nan=False)
    if redact_text(encoded) != encoded or redact_strings(json.loads(encoded)) != json.loads(encoded):
        raise ValueError("unsafe evidence record")
    if path.is_symlink() or path.exists():
        raise ValueError("existing decision record")
    atomic_write_json(path, record, durable=True)
    if read_json(path) != json.loads(encoded):
        raise ValueError("decision readback failed")


def _decision(outcome):
    plan = outcome.plan
    return dict(action=plan.action, required=plan.required, deferred=plan.deferred or outcome.deferred,
                blocked=plan.blocked_required, advisory=plan.advisory, rating=outcome.applied_rating,
                ranges=plan.advisory_ranges, refuted=outcome.refuted, reason=plan.reason)


def _unresolved(operation, evidence):
    """An opt-out or a new question cannot sidestep a pending job across transfer."""
    affected = {m.identity for m in evidence.slices}
    pending = set()
    for reservation in operation.glob("referee-*.json"):
        if reservation.name.endswith(".decision.json"):
            continue
        key = reservation.stem[len("referee-"):]
        require_sha256(key)
        if reservation.is_symlink():
            raise ValueError("unsafe prior intent")
        record = read_json(reservation)
        if not isinstance(record, dict) or record.get("operation_id") != key:
            raise ValueError("unverifiable prior intent")
        if (not isinstance(record.get("slices"), list) or not record["slices"]
                or any(not isinstance(value, str) for value in record["slices"])
                or set(record["slices"]) != set(record["used"])):
            raise ValueError("unknown ownership of previous job")
        for value in record["slices"]:
            require_sha256(value)
        if affected.isdisjoint(record["slices"]):
            continue
        terminal = reservation.with_suffix(".decision.json")
        if terminal.is_symlink():
            raise ValueError("unsafe previous disposition")
        outcome = read_json(terminal)
        if not isinstance(outcome, dict) or outcome.get("case") != key:
            pending.add(key)
    return pending


def _review_pins(waits):
    return {w.assignment: [w.receipt, w.worker_pin, w.completion_pin] for w in waits}


def _fresh_recheck(previous, evidence):
    """A grouped independent recheck spends one original review slot per member."""
    counts = previous["used"]
    prior = previous.get("waits")
    current = _review_pins(evidence.waits)
    rejected = set(previous["rejected"])
    # An older list of receipts cannot establish independent completion.
    if (not isinstance(prior, dict) or prior.keys() != current.keys()
            or not rejected or not rejected <= prior.keys()):
        return False
    used = set()
    for pins in prior.values():
        if not isinstance(pins, list) or len(pins) != 3:
            return False
        for pin in pins:
            require_sha256(pin)
            used.add(pin)
    for assignment, pins in current.items():
        if assignment not in rejected and pins == prior[assignment]:
            continue  # Carry forward only an unchanged approval for this assignment.
        if not used.isdisjoint(pins):
            return False
    return all(counts[m.identity] + 1 == m.used and (m.limit is None or m.used <= m.limit)
               for m in evidence.slices)


def _retained_stop(path, evidence, binding, plan, host, route):
    """An independent approval on the same facts may retire only the matching rejection."""
    previous = read_json(path)
    terminal = path.with_suffix(".decision.json")
    if (not isinstance(previous, dict) or previous.get("snapshot_digest") != binding.snapshot_digest
            or previous.get("operation_id") != case_key(evidence, plan)
            or not _fresh_recheck(previous, evidence)):
        return _hold("recheck inputs changed")
    require_sha256(evidence.recheck_of)
    record = policy.decode_reply(read_verified(path.parent, terminal.relative_to(path.parent),
                                               evidence.recheck_of).decode())
    if (record["case"] != previous["operation_id"] or record["action"] != "independent-recheck"
            or record["required"] or record["advisory"] or record["blocked"]
            or not set(plan.advisory) <= set(record["deferred"])
            or record["disposition"] not in ("not-submitted", "rejected", "accepted")):
        return _hold("prior recheck disposition changed")
    if record["disposition"] != "not-submitted":
        intent = policy.ReplayIntent(record["case"], previous["snapshot_digest"], previous["packet_digest"])
        prior = host.recover(intent, route)
        if (not isinstance(prior, Observation) or prior.receipt_digest != record["receipt"]
                or not prior.matches(intent, previous)
                or prior.settlement.disposition != record["disposition"]):
            return _hold("previous wait or settlement unavailable")
    return policy.OutcomeReplay(policy.SlatePlan("check_approval"), deferred=tuple(record["deferred"]))


def _attempt(operation, evidence, binding, state, plan, host, project, native_host, workers):
    mode = plan.action
    key = case_key(evidence, plan)
    path = operation / ("referee-" + key + ".json")
    terminal = path.with_suffix(".decision.json")
    if path.is_symlink() or terminal.is_symlink():
        return _hold("unsafe prior intent")
    recovered = path.exists()
    route = host.route(evidence, mode)
    qualified = _eligible(evidence, state, mode, route, native_host)
    if not qualified and mode != "convergence":
        return _hold("no permitted qualified route")
    if evidence.rechecked:
        if not recovered or not terminal.is_file():
            return _hold("verdict recheck cannot start a new question")
        if mode == "convergence":
            return _retained_stop(path, evidence, binding, plan, host, route)
    # Intersection precedes projection, including any assembly of private excerpts.
    packet = project() if qualified else None
    assignment = policy.render_request(state, packet) if qualified else None
    if qualified and mode == "convergence":
        data = policy.decode_reply(packet.payload.decode())
        if (data["verified_closures"] or data["observed_regressions"]) and not evidence.progress_pin:
            return _hold("unbound progress history")
        if any(member.limit is not None and data["remaining_review_slots"] > member.limit - member.used
               for member in evidence.slices):
            return _hold("overstated review allowance")
        if data["stop_needs_independent_recheck"] != (not state.approvals_verified):
            return _hold("unverified recheck cost")
    intent = policy.ReplayIntent(key, binding.snapshot_digest,
                                 packet.digest if qualified else _digest(["not-submitted", key]))
    reservation = dict(
        **asdict(intent), mode=mode, round=binding.round_id, assessments=evidence.assessments,
        waits=_review_pins(evidence.waits), reports=sorted(w.report for w in evidence.waits),
        slices=sorted(m.identity for m in evidence.slices),
        used={m.identity: m.used for m in evidence.slices},
        rejected=sorted(w.assignment for w in evidence.waits if w.verdict == "REQUEST_CHANGES"),
        route=route.name if qualified else None, capability=route.capability_digest if qualified else None,
        model=route.model if qualified else None, assignment=sha256(assignment) if qualified else None,
        scoped_consent=all(m.allow_same_model for m in evidence.slices),
    )
    if not recovered:
        if terminal.exists():
            return _hold("orphaned disposition")
        _record(path, reservation)
    elif evidence.rechecked:
        # Replay a rating on identical facts to rebuild the slate. Never
        # apply an old work selection or launch during a verdict-only recheck.
        previous = read_json(path)
        if not _fresh_recheck(previous, evidence):
            return _hold("recheck assignment or budget mismatch")
        for field in ("waits", "reports", "assessments", "round", "used", "rejected"):
            reservation[field] = previous[field]
    if read_json(path) != reservation:
        return _hold("prior case needs independent reconciliation")

    def revalidate():
        current = host.route(evidence, mode)
        if (current != route or read_json(path) != reservation
                or _eligible(evidence, state, mode, current, native_host) != qualified
                or (qualified and policy.render_request(state, project()) != assignment)):
            raise ValueError("round changed")

    revalidate()
    if not qualified:
        if recovered and not terminal.exists():
            return _hold("unresolved prior intent, readback only")
        # No submitted call. An uncertain submission must never enter this branch.
        result = policy.fallback_convergence(
            state, proof_ready=host.proof_ready(state),
            stop_needs_independent_recheck=not state.approvals_verified,
        )
        receipt, disposition = None, "not-submitted"
    else:
        if recovered:
            # Read original external evidence again. Journal bytes alone are insufficient.
            observed = host.recover(intent, route)
        else:
            # Only this text goes to the worker. The host keeps intent and route private.
            completed = host.dispatch(intent, assignment.decode(), route)
            revalidate()
            observed = host.verify_wait(intent, completed, route)
        if not isinstance(observed, Observation) or not observed.matches(intent, reservation):
            return _hold("missing or mismatched native wait, readback only")
        if observed.worker_id in workers:
            return _hold("referee worker already answered another question")
        workers.add(observed.worker_id)
        receipt = observed.receipt_digest
        require_sha256(receipt)
        settled = observed.settlement
        disposition = settled.disposition
        result = policy.replay_outcome(
            state, intent, intent, packet, settled, already_applied=False, proof_ready=observed.proof_ready,
        )
    revalidate()
    if result.plan.action == "advisory-fold":
        selected = result.plan.advisory
        screened = policy.screen_mixed(
            replace(result.plan, action="mandatory"), proof_ready=selected, inseparable=host.inseparable(state),
        )
        if screened.advisory != selected:
            retained = () if disposition == "accepted" else screened.advisory
            result = policy._advisory_outcome(plan, retained, not state.approvals_verified)
    if result.plan.action == "independent-recheck" and not evidence.recheck_allowed:
        result = replace(result, plan=replace(result.plan, action="hold", reason="verdict recheck prohibited"))
    final = dict(case=key, receipt=receipt, disposition=disposition, **_decision(result))
    if evidence.rechecked:
        if result.plan.action == "check_approval":
            # Adjudication itself may have settled the last open finding.
            prior = read_verified(operation, terminal.relative_to(operation), evidence.recheck_of)
            previous = policy.decode_reply(prior.decode())
            if previous.get("action") != "check_approval":
                return _hold("prior final ruling changed")
        else:
            previous = read_json(terminal)
        if (result.next_state is None or not isinstance(previous, dict)
                or any(previous.get(key) != json.loads(json.dumps(final[key]))
                       for key in ("case", "receipt", "disposition", "rating", "refuted"))):
            return _hold("prior ruling cannot be verified")
        return result
    if recovered and host.unapplied(intent) is not True:
        return _hold("prior decision unavailable or already applied")
    if recovered and terminal.exists():
        if read_json(terminal) != json.loads(json.dumps(final)):
            return _hold("prior disposition changed")
    elif recovered and (disposition != "accepted" or result.plan.action == "hold"):
        # A rejected result can restore a recorded fallback, never invent one.
        return _hold("original disposition unavailable, readback only")
    else:
        _record(terminal, final)
    return result


def run_polish_round(store, *, owner, host, scope, manifest, digest, coordinator):
    """Run on trusted host observations only, never a caller-supplied verdict.

    The same verified reader must re-observe assignments, permissions, tested
    heads, prior obligations, proof and job authority after waits and on resume.
    No result here grants approval. A recheck is a separate one-shot assignment.
    """
    def read():
        current = policy.read_private_review_round(
            store, owner=owner, host=host, scope=scope, manifest=manifest, digest=digest,
        )
        originals = tuple(read_verified(root, locator, pin) for locator, pin in current.report_pins)
        return current, originals, coordinator.observe(current, originals) if coordinator is not None else None

    def project():
        if read() != (binding, originals, evidence):
            raise ValueError("private round changed")
        return coordinator.project(state, plan, originals)

    try:
        root = store.root.resolve(strict=True)
        binding, originals, evidence = read()
        if evidence is None:
            return _hold("native coordinator unavailable")
        state = joint_state(evidence, binding)
        if evidence.rechecked and not state.approvals_verified:
            return _hold("repeat rejection on unchanged evidence")
        operation = operation_path(root, binding.operation_id)
        if operation.resolve(strict=True) != operation or not operation.is_dir():
            return _hold("missing original operation")
        lock = operation / "polish-referee.lock"
        if lock.is_symlink():
            return _hold("unsafe operation")
        with exclusive_lock(lock, blocking=False) as acquired:
            if not acquired or read() != (binding, originals, evidence):
                return _hold("busy or stale operation")
            # At most one adjudication per distinct open finding and one final
            # convergence question. No retry even after a coordinator handoff.
            workers = set()
            for _ in range(len(state.findings) + 1):
                plan = policy.classify_slate(state)
                if evidence.rechecked and plan.action not in ("adjudicate", "convergence") and not (
                    plan.action == "check_approval" and workers
                ):
                    return _hold("verdict recheck requires a verified prior decision")
                pending = _unresolved(operation, evidence)
                if pending:
                    if plan.action not in ("adjudicate", "convergence"):
                        return _hold("unresolved prior intent, readback only")
                    key = case_key(evidence, plan)
                    if pending != {key} and not (operation / f"referee-{key}.decision.json").is_file():
                        return _hold("earlier job needs reconciliation")
                if plan.action == "mandatory":
                    plan = policy.screen_mixed(
                        plan, proof_ready=coordinator.proof_ready(state),
                        inseparable=coordinator.inseparable(state),
                    )
                    result = policy.OutcomeReplay(plan, deferred=plan.deferred)
                elif plan.action in ("adjudicate", "convergence"):
                    result = _attempt(operation, evidence, binding, state, plan, coordinator, project, host, workers)
                    if result.next_state is not None:
                        state = result.next_state
                        continue
                else:
                    result = policy.OutcomeReplay(plan, deferred=plan.deferred)
                if _unresolved(operation, evidence):
                    return _hold("unfinished prior job, readback only")
                if read() != (binding, originals, evidence):
                    return _hold("changed round after proof")
                if result.plan.action in ("check_approval", "independent-recheck") and not state.approvals_verified:
                    if plan.action == "check_approval" and not workers:
                        return _hold("no referee decision to recheck")
                    if not state.review_slot or evidence.rechecked or not evidence.recheck_allowed:
                        return _hold("original rejection needs owner resolution")
                    result = replace(result, plan=replace(result.plan, action="independent-recheck"))
                return result
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError):
        return _hold("missing or uncertain referee evidence, readback only")
    return _hold("unresolved disputes")


def verified_closures(assignments, observations, tested_pins):
    """Credit an advisory only when every assigned consumer has verified closure.

    Keys are (finding, consumer). The host supplies independently observed check
    digests and closure verdicts. An extra result cannot cover a missing consumer.
    """
    covered = {}
    for (finding, consumer), check in assignments.items():
        require_sha256(check)
        snapshot = tested_pins.get(consumer)
        outcome = observations.get((finding, consumer))
        passed = (snapshot is not None and outcome is not None
                  and outcome[:2] == (snapshot, check) and len(outcome) == 3 and outcome[2] is True)
        if passed:
            require_sha256(snapshot)
        covered[finding] = covered.get(finding, True) and passed
    return tuple(sorted(finding for finding, passed in covered.items() if passed))
