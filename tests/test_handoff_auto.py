"""`handoff --auto` saves before a host stops the session, so it reads nothing it can do without (#311)."""
import re
from pathlib import Path

from claudna.session_store.continuity import _validate_handoff

SKILL = Path(__file__).resolve().parent.parent / "skills" / "session"
AUTO = (SKILL / "handoff-auto.md").read_text(encoding="utf-8")


def test_the_unattended_handoff_goes_straight_to_its_own_file():
    entry = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert "with `--auto`, `handoff-auto.md` instead" in entry
    assert "`handoff --auto` skips it" in entry


def test_the_unattended_handoff_needs_no_other_file_and_no_network():
    # The one link is for an interrupted workflow that has no record in the handoff yet.
    assert re.findall(r"\]\(([^)]+)\)", AUTO) == ["../_shared/workflow-continuity.md"]
    assert not re.search(r"`(gh|grep|git log|git fetch) ", AUTO)


def test_the_document_it_shows_is_one_the_writer_accepts():
    document = AUTO.split("<<'HANDOFF'\n")[1].split("HANDOFF\n")[0]
    document = document.replace("<absolute path to the session working directory>", "/work")
    document = document.replace("<the time from step 1>", "2026-12-29T12:00:00Z")
    fields, evidence = _validate_handoff(document)
    assert fields["schema_version"] == "2" and not evidence
