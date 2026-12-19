"""Frozen contract examples, not an implementation of native claim admission."""

import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fixture_identity(entries):
    """Paper identity oracle, without a live owner record or worker."""
    rows = {identity: [status, digest(body) if body else None] for identity, status, body, _ in entries}
    if len(rows) != len(entries):
        return None
    payload = {"version": 1, "workflow": "ironclad", "owner": "owner",
               "round": "round-1", "pins": ["plan-sha"], "roster": sorted(rows.items())}
    return digest(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())


def test_accepted_view_uses_original_not_a_mutable_later_read():
    original = b"A1 [blocker] No tested rollback.\n"
    accepted = digest(original)
    later = b"A1 [info] Rollback is available.\n"
    assert digest(later) != accepted
    assert digest(bytes(original)) == accepted
    ironclad = (ROOT / "skills/ironclad/SKILL.md").read_text()
    assert ironclad.index("pin them before extracting findings") < ironclad.index("Deduplicate:")
    handoff = (ROOT / "skills/ironclad/synthesis-handoff.md").read_text()
    assert "same immutable bytes" in handoff and "never substitute a reread" in handoff


def test_packet_identity_ignores_order_and_locators_but_not_drift():
    roster = [("review-a", "completed", b"A1 [blocker] No tested rollback.", "scratch-a"),
              ("review-b", "missing", None, "scratch-b")]
    identity = fixture_identity(roster)
    assert identity == fixture_identity([(key, state, body, "other") for key, state, body, _ in reversed(roster)])
    assert identity != fixture_identity([("review-a", "completed", b"changed", "scratch-a"), roster[1]])
    assert fixture_identity([*roster, roster[0]]) is None


@pytest.mark.parametrize(("claim", "readback", "launch"), [
    ("won", "match", True),
    ("won", "missing", False),
    ("won", "wrong-owner", False),
    ("duplicate", "match", False),
    ("contention", "match", False),
    ("unavailable", "missing", False),
])
def test_expected_admission_for_competing_or_unverified_claims(claim, readback, launch):
    assert (claim == "won" and readback == "match") is launch
    handoff = (ROOT / "skills/ironclad/synthesis-handoff.md").read_text()
    for gate in ("documented atomic exclusive claim", "independently read back",
                 "Only the observed winner may launch", "Do not clear, take over"):
        assert gate in handoff


def test_round_claim_is_independent_of_changed_accepted_packet():
    original = [("review-a", "completed", b"original", "scratch")]
    changed = [("review-a", "completed", b"changed", "scratch"),
               ("review-b", "missing", None, None)]
    assert fixture_identity(original) != fixture_identity(changed)
    claims = {}

    def claim(round_id, packet):
        key = ("ironclad", "original-owner", round_id)
        if key in claims:
            return False
        claims[key] = fixture_identity(packet)
        return True

    assert claim("existing-round-1", original)
    assert not claim("existing-round-1", changed)
    assert claims[("ironclad", "original-owner", "existing-round-1")] == fixture_identity(original)
    assert claim("fresh-round-2", changed)
    handoff = (ROOT / "skills/ironclad/synthesis-handoff.md").read_text()
    assert "at most once per logical review round" in handoff
    assert "not in the claim key" in handoff and "never permit a second" in handoff
