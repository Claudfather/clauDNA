"""A handoff write moves its own session's scoped pointer (#496).

``session-store handoff-write`` publishes the save it writes for the session's
own workspace, so a handoff no longer needs a second ``continuity publish`` that
the model can skip. The compare-and-swap expects the reference that workspace
named as the session opened, which the store's SessionStart records.
"""
from __future__ import annotations

import io
import json
import shutil
import sys
from pathlib import Path

import pytest
from conftest import ACTOR, ORIGIN, fire

import claudna.session_store.continuity as continuity
from claudna.session_store.cli import main
from claudna.session_store.continuity import (canonical_scope, publish_reference, reference_hash,
                                              resolve_predecessor, scope_hash)
from claudna.session_store.fsio import ensure_dir, read_json

pytestmark = pytest.mark.usefixtures("quiet_hooks")


def handoff(cwd, note: str) -> str:
    return (f"---\ncwd: {cwd}\nlast_updated: 2026-11-16T12:00:00Z\nschema_version: 2\n---\n\n"
            f"## Next Steps\n- 2026-11-16T12:00:00Z — {note}\n")


def own_ref(sid: str) -> dict:
    return {"kind": "handoff", "native_sid": sid, "relative_path": "handoff.md", "workflow_selector": "session"}


def opened(store, sid: str, workspace, *, source: str = "startup"):
    """A session opened the way Claude Code opens one: through the store's SessionStart hook."""
    assert fire(store, "SessionStart", sid, workspace, source=source) == f"session opened ({source})"
    return store.session(sid)


def write(store, monkeypatch, capsys, sid: str, workspace, note: str, *extra):
    """One handoff-write through the CLI, as the session skill runs it. No continuity publish follows it."""
    monkeypatch.setenv("CLAUDE_SESSION_ID", sid)
    monkeypatch.setattr(sys, "stdin", io.StringIO(handoff(workspace, note)))
    code = main(["handoff-write", "--session", sid, "--host", "claude", "--root", str(store.root),
                 "--json", *extra])
    return code, json.loads(capsys.readouterr().out)


def resolve(store, monkeypatch, sid: str, workspace):
    """What a fresh session's resume, and its SessionStart briefing, resolve in that workspace."""
    monkeypatch.setenv("CLAUDE_SESSION_ID", sid)
    return resolve_predecessor(store, current_sid=sid, host="claude", scope=f"workspace:{workspace}",
                               kind="handoff")


def index_path(store, workspace):
    return store.root / "continuity" / scope_hash(canonical_scope(f"workspace:{workspace}")) / "index.json"


def index_refs(store, workspace) -> list:
    return read_json(index_path(store, workspace))["refs"]


def published_predecessor(store, monkeypatch, workspace, sid: str = "previous"):
    """A predecessor whose save the pointer names, published the way step 7 did before #496."""
    handle = opened(store, sid, workspace)
    handle.paths.handoff.write_text(handoff(workspace, "from the predecessor"))
    monkeypatch.setenv("CLAUDE_SESSION_ID", sid)
    return publish_reference(store, current_sid=sid, host="claude", scope=f"workspace:{workspace}",
                             kind="handoff", workflow="session", relative_path="handoff.md")


@pytest.fixture
def workspace(tmp_path):
    path = tmp_path / "workspace"
    path.mkdir()
    return path


def test_a_handoff_write_moves_the_pointer_off_its_predecessor(store, workspace, monkeypatch, capsys):
    """#496: no continuity publish runs after the write, and the next fresh session still resumes it."""
    published_predecessor(store, monkeypatch, workspace)
    current = opened(store, "current", workspace)

    code, _ = write(store, monkeypatch, capsys, "current", workspace, "from the current session")
    assert code == 0
    opened(store, "next", workspace)
    selected = resolve(store, monkeypatch, "next", workspace)

    assert (selected.status, selected.source_sid) == ("found", "current")  # before #496: ("found", "previous")
    assert selected.handoff_path == current.paths.handoff


def test_the_write_reports_its_publication_and_keeps_its_own_pointer(store, workspace, monkeypatch, capsys):
    predecessor = published_predecessor(store, monkeypatch, workspace)
    current = opened(store, "current", workspace)
    assert read_json(current.paths.dir / continuity.START_PATH) == {
        "version": 1, "native_sid": "current", "scope": canonical_scope(f"workspace:{workspace}"),
        "workflow_selector": "session", "reference_hash": predecessor.reference_hash}

    code, result = write(store, monkeypatch, capsys, "current", workspace, "from the current session")

    assert code == 0 and result["status"] == "found" and result["handoff_path"] == str(current.paths.handoff)
    assert result["publish"] == {"status": "published", "scope": f"workspace:{workspace.resolve()}",
                                 "source_sid": "current", "reference_hash": reference_hash(own_ref("current")),
                                 "reason": None}
    assert index_refs(store, workspace) == [own_ref("current")]
    code, again = write(store, monkeypatch, capsys, "current", workspace, "later in the same session")
    assert code == 0 and again["publish"]["status"] == "published"
    assert index_refs(store, workspace) == [own_ref("current")]


def test_a_pointer_another_session_published_after_this_one_opened_is_left_in_place(store, workspace,
                                                                                    monkeypatch, capsys):
    published_predecessor(store, monkeypatch, workspace)
    opened(store, "left", workspace)
    right = opened(store, "right", workspace)  # both open while the pointer names the predecessor

    assert write(store, monkeypatch, capsys, "left", workspace, "left's work")[1]["publish"]["status"] == "published"
    code, result = write(store, monkeypatch, capsys, "right", workspace, "right's work")

    assert code == 0 and result["handoff_path"] == str(right.paths.handoff)  # the save itself stands
    assert result["publish"]["status"] == "conflict" and result["publish"]["source_sid"] == "left"
    assert "after this session opened" in result["publish"]["reason"]
    assert index_refs(store, workspace) == [own_ref("left")]
    opened(store, "next", workspace)
    assert resolve(store, monkeypatch, "next", workspace).source_sid == "left"


def test_without_a_start_record_only_an_empty_slot_or_its_own_pointer_is_published(store, workspace, tmp_path,
                                                                                   monkeypatch, capsys):
    """A session opened without the store's SessionStart (one resumed across this change) has no record."""
    published_predecessor(store, monkeypatch, workspace)
    origin = {"cwd": str(workspace), "repo": None, "branch": None, "head": None}
    store.session("unrecorded").open_session("startup", actor=ACTOR, origin=origin, transcript_path=None,
                                             agent_cli="claude")

    code, result = write(store, monkeypatch, capsys, "unrecorded", workspace, "unrecorded work")

    assert code == 0 and result["publish"]["status"] == "conflict"
    assert result["publish"]["source_sid"] == "previous" and "no record" in result["publish"]["reason"]
    assert index_refs(store, workspace) == [own_ref("previous")]
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    store.session("alone").open_session("startup", actor=ACTOR, origin={**origin, "cwd": str(elsewhere)},
                                        transcript_path=None, agent_cli="claude")
    code, result = write(store, monkeypatch, capsys, "alone", elsewhere, "the first save here")
    assert code == 0 and result["publish"]["status"] == "published"
    assert index_refs(store, elsewhere) == [own_ref("alone")]


def test_private_and_capture_off_sessions_stay_local(store, workspace, monkeypatch, capsys):
    published_predecessor(store, monkeypatch, workspace)
    opened(store, "private", workspace).set_private(True)

    code, private = write(store, monkeypatch, capsys, "private", workspace, "private work")
    code_off, capture_off = write(store, monkeypatch, capsys, "manual", workspace, "capture-off work")

    assert code == 0 and private["publish"]["status"] == "local" and "private" in private["publish"]["reason"]
    assert code_off == 0 and capture_off["publish"]["status"] == "local"
    assert "capture-off" in capture_off["publish"]["reason"]
    assert store.session("manual").capture_state() == "artifact-only"
    assert index_refs(store, workspace) == [own_ref("previous")]
    opened(store, "next", workspace)
    assert resolve(store, monkeypatch, "next", workspace).source_sid == "previous"


def test_a_checkpoint_keeps_the_pointer_where_it_is(store, workspace, monkeypatch, capsys):
    published_predecessor(store, monkeypatch, workspace)
    opened(store, "current", workspace)
    opened(store, "next", workspace)

    code, checkpoint = write(store, monkeypatch, capsys, "current", workspace, "checkpointed", "--no-publish")

    assert code == 0 and checkpoint["publish"] == {"status": "kept", "scope": None, "source_sid": None,
                                                   "reference_hash": None,
                                                   "reason": "--no-publish leaves the pointer where it is"}
    assert resolve(store, monkeypatch, "next", workspace).source_sid == "previous"
    code, handed_off = write(store, monkeypatch, capsys, "current", workspace, "handed off")
    assert code == 0 and handed_off["publish"]["status"] == "published"
    assert resolve(store, monkeypatch, "next", workspace).source_sid == "current"


def test_the_start_record_is_the_pointer_as_a_new_session_first_opens(store, workspace, monkeypatch, capsys):
    first = opened(store, "first", workspace)
    record = first.paths.dir / continuity.START_PATH
    assert read_json(record)["reference_hash"] is None  # no pointer yet: the slot was empty

    assert write(store, monkeypatch, capsys, "first", workspace, "the first save")[1]["publish"]["status"] \
        == "published"
    opened(store, "first", workspace, source="resume")  # the same session again: its record is kept
    fire(store, "PreCompact", "first", workspace, trigger="auto")
    fire(store, "SessionStart", "first", workspace, source="compact")
    assert read_json(record)["reference_hash"] is None
    cleared = opened(store, "after-clear", workspace, source="clear")
    assert read_json(cleared.paths.dir / continuity.START_PATH)["reference_hash"] == reference_hash(own_ref("first"))


def test_a_pointer_to_a_session_now_private_is_replaced(store, workspace, monkeypatch, capsys):
    """Resolvers leave it out without naming its session, and the next save takes its place."""
    published_predecessor(store, monkeypatch, workspace)
    store.session("previous").set_private(True)
    opened(store, "current", workspace)
    opened(store, "next", workspace)
    left_out = resolve(store, monkeypatch, "next", workspace)
    assert left_out.status == "none" and "marked private" in left_out.reason and "previous" not in repr(left_out)

    code, result = write(store, monkeypatch, capsys, "current", workspace, "after the private one")

    assert code == 0 and result["publish"]["status"] == "published"
    assert index_refs(store, workspace) == [own_ref("current")]
    assert resolve(store, monkeypatch, "next", workspace).source_sid == "current"


@pytest.mark.parametrize("kept", ["private", "unreadable"])
def test_a_conflict_names_the_other_session_only_while_it_is_public(store, workspace, monkeypatch, capsys, kept):
    """A capture-off session has no private mark to drop its pointer by. Its artifact context says who may see it."""
    opened(store, "right", workspace)
    monkeypatch.setenv("CLAUDE_SESSION_ID", "manual")
    owner = {"current_sid": "manual", "host": "claude"}
    scope = f"workspace:{workspace}"
    continuity.write_handoff(store, **owner, content=handoff(workspace, "manual work"))
    context = continuity.write_context(store, **owner, scope=scope, privacy="public")
    publish_reference(store, **owner, scope=scope, kind="handoff", workflow="session", relative_path="handoff.md")
    if kept == "private":
        continuity.write_context(store, **owner, scope=scope, privacy="private")
    else:
        context.write_text("not json\n")

    code, result = write(store, monkeypatch, capsys, "right", workspace, "right's work")

    assert code == 0 and result["publish"]["status"] == "conflict"
    assert result["publish"]["source_sid"] is None
    assert index_refs(store, workspace) == [own_ref("manual")]


@pytest.mark.parametrize("damage", ["missing", "unreadable", "symlink loop"])
def test_a_save_is_published_beside_an_entry_whose_owner_cannot_be_read(store, workspace, monkeypatch, capsys,
                                                                        damage):
    """The write looks for the private mark at every entry's owner, and none of them can stop it."""
    other = opened(store, "other", workspace)
    other.paths.handoff.write_text(handoff(workspace, "another workflow's save"))
    monkeypatch.setenv("CLAUDE_SESSION_ID", "other")
    publish_reference(store, current_sid="other", host="claude", scope=f"workspace:{workspace}", kind="handoff",
                      workflow="release", relative_path="handoff.md")
    opened(store, "current", workspace)
    if damage == "unreadable":
        other.paths.lifecycle.write_text("not an event\n")
    else:
        shutil.rmtree(other.paths.dir)
        if damage == "symlink loop":
            other.paths.dir.symlink_to(other.paths.dir)

    code, result = write(store, monkeypatch, capsys, "current", workspace, "the current save")

    assert code == 0 and result["publish"]["status"] == "published"
    assert [ref["native_sid"] for ref in index_refs(store, workspace)] == ["other", "current"]


def test_an_unreadable_index_records_nothing_and_never_fails_the_session_start(store, workspace, monkeypatch,
                                                                               capsys):
    scope = canonical_scope(f"workspace:{workspace}")
    index_dir = ensure_dir(store.root / "continuity" / scope_hash(scope))
    (index_dir / "index.json").write_text("not json\n")

    current = opened(store, "current", workspace)
    code, result = write(store, monkeypatch, capsys, "current", workspace, "work")

    assert not (current.paths.dir / continuity.START_PATH).exists()
    assert code == 0 and result["publish"]["status"] == "unavailable"
    assert (index_dir / "index.json").read_text() == "not json\n"


def test_checkpoint_switch_is_in_the_documented_write_command():
    guide = Path(__file__).resolve().parents[1] / "documentation/guides/STORAGE_OWNERSHIP.md"
    usage = next(line for line in guide.read_text().splitlines() if line.startswith("`handoff-write --session "))
    assert "[--no-publish]" in usage.split("`")[1]


def test_failed_start_record_write_is_logged_after_open(store, workspace, monkeypatch):
    from claudna.session_store.cli import run_hook

    handle = store.session("current")
    record = handle.paths.dir / continuity.START_PATH
    real_write = continuity.atomic_write_json

    def fail_record(path, *args, **kwargs):
        if path == record:
            raise PermissionError("fixture write refused")
        return real_write(path, *args, **kwargs)

    monkeypatch.setattr(continuity, "atomic_write_json", fail_record)
    event = {"session_id": handle.sid, "source": "startup", "cwd": str(workspace)}
    run_hook("SessionStart", json.dumps(event), env={"CLAUDNA_STATE_DIR": str(store.root)})
    assert handle.capture_state() == "captured"
    assert not record.exists()
    error = json.loads((handle.paths.hooks / "errors.log").read_text())
    assert error["event"] == "SessionStart" and "PermissionError" in error["error"]


def test_resume_keeps_an_absent_start_record_absent(store, workspace):
    handle = store.session("existing")
    handle.open_session("startup", actor=ACTOR, origin={**ORIGIN, "cwd": str(workspace)}, transcript_path=None,
                        agent_cli="claude")
    opened(store, handle.sid, workspace, source="resume")
    assert not (handle.paths.dir / continuity.START_PATH).exists()


def test_failed_owned_write_leaves_pointer_and_compatibility_copy_intact(store, workspace, monkeypatch, capsys):
    published_predecessor(store, monkeypatch, workspace)
    handle = opened(store, "current", workspace)
    handle.paths.handoff.mkdir()
    legacy = workspace / ".claude" / "session.md"
    legacy.parent.mkdir()
    legacy.write_bytes(b"previous capture\n")
    index = index_path(store, workspace)
    before = index.read_bytes()
    code, result = write(store, monkeypatch, capsys, handle.sid, workspace, "new capture")
    assert code == 2 and result["handoff_path"] is None
    assert "publish" not in result and "legacy_copy" not in result
    assert index.read_bytes() == before and legacy.read_bytes() == b"previous capture\n"


def test_invalid_first_handoff_creates_no_owner_or_publication(store, workspace, monkeypatch, capsys):
    published_predecessor(store, monkeypatch, workspace)
    index = index_path(store, workspace)
    before = index.read_bytes()
    monkeypatch.setenv("CLAUDE_SESSION_ID", "first")
    monkeypatch.setattr(sys, "stdin", io.StringIO(handoff(workspace, "sample").replace("12:00:00Z", "25:00:00Z")))
    assert main(["handoff-write", "--session", "first", "--host", "claude", "--root", str(store.root), "--json"]) == 2
    result = json.loads(capsys.readouterr().out)
    assert "publish" not in result and index.read_bytes() == before
    assert not store.session("first").paths.dir.exists()


def test_a_resume_copy_holds_the_date_it_was_made_from_beside_its_own(store, workspace, monkeypatch, capsys):
    """`aged_from:` is one more header line: the store saves it, and `last_updated:` stays the time of the write."""
    handle = opened(store, "current", workspace)
    legacy = workspace / ".claude" / "session.md"
    legacy.parent.mkdir()
    legacy.write_text("old capture\n")
    copy = handoff(workspace, "carried").replace(
        "schema_version: 2\n", "schema_version: 2\naged_from: 2026-10-01T09:00:00Z\n")
    monkeypatch.setenv("CLAUDE_SESSION_ID", "current")
    monkeypatch.setattr(sys, "stdin", io.StringIO(copy))

    assert main(["handoff-write", "--session", "current", "--host", "claude", "--root", str(store.root),
                 "--json"]) == 0
    result = json.loads(capsys.readouterr().out)

    assert result["publish"]["status"] == "published" and result["legacy_copy"]["status"] == "written"
    assert handle.paths.handoff.read_text() == copy and legacy.read_text() == copy
    fields, _ = continuity._validate_handoff(copy)
    assert fields["last_updated"] == "2026-11-16T12:00:00Z" and fields["aged_from"] == "2026-10-01T09:00:00Z"


REFERENCES = (b"<!-- claudlobby first-adoption canonical references begin -->\r\n"
              b'{"task": "fixture"}\r\n<!-- claudlobby first-adoption canonical references end -->\r\n')
# The byte 0xFF is not UTF-8: a block is kept whatever it holds.
NOTE = b"<!-- site note begin -->\n- kept as it is \xff \n<!-- site note end -->\n"


@pytest.mark.parametrize("options", [(), ("--no-publish",)], ids=["handoff", "checkpoint"])
def test_a_save_keeps_the_blocks_others_wrote_in_both_files(store, workspace, monkeypatch, capsys, options):
    """The model leaves the blocks out of what it sends; the files keep their own, the last one last."""
    handle = opened(store, "current", workspace)
    legacy = workspace / ".claude" / "session.md"
    legacy.parent.mkdir()
    legacy.write_bytes(b"old capture\n" + NOTE + b"## Next Steps\n- old step\n" + REFERENCES)
    handle.paths.handoff.write_bytes(handoff(workspace, "first save").encode() + NOTE)

    for note in ("new capture", "a later capture"):  # the second save must not stack them
        code, result = write(store, monkeypatch, capsys, handle.sid, workspace, note, *options)
        assert code == 0 and result["legacy_copy"]["status"] == "written"
        assert legacy.read_bytes() == handoff(workspace, note).encode() + NOTE + REFERENCES
        assert handle.paths.handoff.read_bytes() == handoff(workspace, note).encode() + NOTE


def test_a_block_sent_back_changed_gives_way_to_the_one_in_the_file(workspace):
    new = handoff(workspace, "new").encode()
    sent = new + NOTE.replace(b"kept", b"edited") + b"## Decisions\n- one\n"
    assert continuity._keep_foreign_blocks(b"old\n" + NOTE, sent) == new + b"## Decisions\n- one\n" + NOTE


def test_a_marker_without_its_pair_is_not_a_block_and_hides_none(workspace):
    sent = handoff(workspace, "new").encode()
    lone = b"<!-- other begin -->\ntext\n"
    assert continuity._keep_foreign_blocks(lone, sent) == sent
    assert continuity._keep_foreign_blocks(lone + NOTE, sent) == sent + NOTE


def test_a_block_that_fills_the_file_never_refuses_the_save(store, workspace, monkeypatch, capsys):
    """The session's own handoff is saved with it; the copy reports that it could not follow."""
    handle = opened(store, "current", workspace)
    legacy = workspace / ".claude" / "session.md"
    legacy.parent.mkdir()
    big = NOTE.replace(b"as it is", b"x" * (continuity.HANDOFF_LIMIT - len(NOTE)))
    legacy.write_bytes(big)
    handle.paths.handoff.write_bytes(big)
    code, result = write(store, monkeypatch, capsys, handle.sid, workspace, "new")
    assert code == 0 and handle.paths.handoff.read_bytes() == handoff(workspace, "new").encode() + big
    assert result["legacy_copy"]["status"] == "failed" and legacy.read_bytes() == big


def test_the_copy_never_adds_host_references_that_the_file_does_not_hold(workspace):
    legacy = workspace / ".claude" / "session.md"
    legacy.parent.mkdir()
    legacy.write_text("old capture\n")
    result = continuity.write_legacy_copy(handoff(workspace, "new") + REFERENCES.decode(),
                                          origin={"cwd": str(workspace)}, env={})
    assert result["status"] == "failed" and legacy.read_text() == "old capture\n"


def test_copy_accepts_an_unchanged_final_reference_block_and_refuses_ambiguous_markers(workspace):
    legacy = workspace / ".claude" / "session.md"
    legacy.parent.mkdir()
    tail = ("<!-- claudlobby first-adoption canonical references begin -->\n"
            "```json\n{}\n```\n<!-- claudlobby first-adoption canonical references end -->\n")
    content = handoff(workspace, "updated") + tail
    legacy.write_text(handoff(workspace, "previous") + tail)
    origin = {"cwd": str(workspace)}
    assert continuity.write_legacy_copy(content, origin=origin, env={})["status"] == "written"
    assert legacy.read_bytes() == content.encode()
    for malformed in (tail.splitlines()[0], tail + "trailing notes\n", tail + tail,
                      "<!-- claudlobby first-adoption reference refresh begin -->\n" + tail):
        previous = (handoff(workspace, "previous") + malformed).encode()
        legacy.write_bytes(previous)
        assert continuity.write_legacy_copy(content, origin=origin, env={})["status"] == "failed"
        assert legacy.read_bytes() == previous
