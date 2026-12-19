"""Unscored adjudication packet fixtures; no provider calls or release evidence."""
from __future__ import annotations

import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from claudna.referee import AdjudicationSubject, NeutralExcerpt, project_adjudication

FIXTURES = Path(__file__).parent / "fixtures" / "referee_private_round"


@pytest.mark.parametrize("name", ["r-13f1", "r-716c", "r-8c2b", "r-a249"])
def test_unscored_packet_reconstructs_union_from_two_exact_reports(name):
    directory = FIXTURES / name
    fixture = json.loads((directory / "source.json").read_bytes())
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
