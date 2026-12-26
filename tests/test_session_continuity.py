"""Owner-bound handoff references and filesystem continuity contracts."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import ACTOR

import claudna.session_store.continuity as continuity
from claudna.session_store.continuity import (
    CONTEXT_PATH,
    INDEX_LIMIT,
    ContinuityError,
    canonical_scope,
    import_legacy,
    publish_reference,
    resolve_predecessor,
    scope_hash,
    write_context,
    write_handoff,
)
from claudna.session_store.fsio import atomic_write_json, ensure_dir, read_json
from claudna.session_store.project import load_lifecycle


def opened(store, sid: str, workspace: Path, *, provider: str = "claude", private: bool = False):
    handle = store.session(sid)
    handle.open_session("startup", actor=ACTOR,
                        origin={"cwd": str(workspace), "repo": None, "branch": None, "head": None},
                        transcript_path=None, agent_cli=provider)
    if private:
        handle.set_private(True)
    return handle


def handoff(cwd: str = "/work", *, updated: str = "2026-11-11T12:00:00Z", workflow_section: str = "") -> str:
    return (f"---\ncwd: {cwd}\nlast_updated: {updated}\nschema_version: 2\n---\n\n"
            f"{workflow_section}"
            "## Activity\n- 2026-11-11T12:00:00Z — completed work\n")


@pytest.mark.parametrize("fraction", ["5", "123", "12345", "123456", "1234567"])
def test_handoff_timestamp_accepts_iso_fractional_seconds(fraction):
    timestamp = f"2026-11-11T12:00:00.{fraction}Z"
    fields, has_workflow_evidence = continuity._validate_handoff(handoff(updated=timestamp))
    assert not has_workflow_evidence
    assert fields["last_updated"] == timestamp


@pytest.mark.parametrize("timestamp", [
    "2026-02-30T12:00:00.5Z",
    "2026-11-11T12:00:00.12345+03:00",
])
def test_handoff_timestamp_fraction_normalization_keeps_calendar_and_utc_validation(timestamp):
    with pytest.raises(ContinuityError):
        continuity._validate_handoff(handoff(updated=timestamp))


@pytest.mark.parametrize("privacy", [None, "private", "public"])
def test_grok_binding_keeps_explicit_artifact_privacy(store, tmp_path, monkeypatch, privacy):
    sid = "00000000-0000-4000-8000-000000000025"
    folder = tmp_path / sid / "files"
    folder.mkdir(parents=True)
    for name in ("CODEX_THREAD_ID", "CODEX_SESSION_ID", "CLAUDE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "GROK_SESSION_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CURSOR_AGENT", "1")
    monkeypatch.setenv("CURSOR_CONVERSATION_ID", sid)
    monkeypatch.setenv("CURSOR_AGENT_STORE_FILES_DIR", str(folder))
    scope = f"workspace:{tmp_path}"
    owner = store.session(sid)
    path = owner.paths.artifacts / "report.md"
    path.parent.mkdir(parents=True)
    path.write_text("private fixture")
    if privacy:
        write_context(store, current_sid=sid, host="grok-build", scope=scope, privacy=privacy)

    def available():
        result = continuity.selected_artifact(store, current_sid="reader", host="codex", scope=scope,
                                              from_session=sid, path=path)
        return result.status == "found"

    assert available() == (privacy == "public")
    owner.bind_grok_coordinator(str(tmp_path))
    assert available() == (privacy == "public")
    write_context(store, current_sid=sid, host="grok-build", scope=scope, privacy="private")
    assert not available()


def source_file(tmp_path: Path, content: str = "legacy handoff\n") -> tuple[Path, str]:
    source = tmp_path / "legacy" / "handoff.md"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(content)
    return source, hashlib.sha256(source.read_bytes()).hexdigest()


def public_manual(store, sid: str, host: str, scope: dict, monkeypatch):
    identity(monkeypatch, sid, host)
    write_context(store, current_sid=sid, host=host, scope=scope, privacy="public")


def identity(monkeypatch, sid: str, host: str = "claude"):
    monkeypatch.setenv("CLAUDE_SESSION_ID" if host == "claude" else "CODEX_THREAD_ID", sid)


def test_scope_is_canonical_tagged_and_bounded(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(workspace, target_is_directory=True)
    canonical = canonical_scope(f"workspace:{alias}")
    assert canonical == {"kind": "workspace", "value": str(workspace.resolve())}
    assert scope_hash(canonical) != scope_hash(canonical_scope("runtime:" + str(workspace.resolve())))
    assert canonical_scope("runtime:" + "x" * 256)["value"] == "x" * 256
    with pytest.raises(ContinuityError, match="256 bytes"):
        canonical_scope("runtime:" + "x" * 257)
    with pytest.raises(ContinuityError):
        canonical_scope("runtime:bad\nkey")
    with pytest.raises(ContinuityError, match="absolute"):
        canonical_scope("workspace:relative")


def test_handoff_write_is_v2_atomic_owner_bound_and_does_not_create_events(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    opened(store, "owner", workspace)
    identity(monkeypatch, "owner")
    handle = store.session("owner")
    before = load_lifecycle(handle.paths).events

    path = write_handoff(store, current_sid="owner", host="claude", content=handoff(str(workspace)))

    assert path == handle.paths.handoff and path.read_text() == handoff(str(workspace))
    assert path.stat().st_mode & 0o777 == 0o600
    assert [e["kind"] for e in load_lifecycle(handle.paths).events] == [e["kind"] for e in before]
    with pytest.raises(ContinuityError, match="repeats cwd"):
        write_handoff(store, current_sid="owner", host="claude",
                      content=handoff().replace("cwd: /work\n", "cwd: /work\ncwd: /elsewhere\n"))
    with pytest.raises(ContinuityError, match="UTC"):
        write_handoff(store, current_sid="owner", host="claude",
                      content=handoff(updated="2026-11-11T12:00:00+03:00"))
    with pytest.raises(ValueError, match="identity"):
        write_handoff(store, current_sid="someone-else", host="claude", content=handoff())


def test_capture_off_context_publishes_only_public_scoped_artifact(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    identity(monkeypatch, "manual")
    artifact = store.session("manual").paths.artifacts / "trace.txt"
    ensure_dir(artifact.parent)
    artifact.write_text("metadata-only artifact")
    context_path = write_context(store, current_sid="manual", host="claude", scope=scope, privacy="public")
    assert context_path.relative_to(store.session("manual").paths.dir).as_posix() == CONTEXT_PATH
    assert store.session("manual").capture_state() == "artifact-only"
    assert load_lifecycle(store.session("manual").paths).events == []
    published = publish_reference(store, current_sid="manual", host="claude", scope=scope,
                                  kind="artifact", workflow="scan", relative_path="artifacts/trace.txt")
    assert published.status == "found" and published.artifact_path == artifact
    index_path = store.root / "continuity" / scope_hash(scope) / "index.json"
    index = read_json(index_path)
    assert index["scope"] == scope and len(index["refs"]) == 1
    assert index_path.stat().st_mode & 0o777 == 0o600

    opened(store, "next", workspace)
    identity(monkeypatch, "next")
    selected = resolve_predecessor(store, current_sid="next", host="claude", scope=scope,
                                   kind="artifact", workflow="scan")
    assert selected.status == "found" and selected.source_sid == "manual"
    assert selected.artifact_path == artifact

    identity(monkeypatch, "manual")
    write_context(store, current_sid="manual", host="claude", scope=scope, privacy="private")
    identity(monkeypatch, "next")
    revoked = resolve_predecessor(store, current_sid="next", host="claude", scope=scope,
                                  kind="artifact", workflow="scan")
    assert revoked.status == "unavailable" and revoked.source_sid is None and revoked.candidate_sids == ()


def test_reference_cas_ambiguity_and_explicit_workflow_selection(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    first = opened(store, "first", workspace)
    second = opened(store, "second", workspace)
    first.paths.handoff.write_text(handoff(str(workspace)))
    second.paths.handoff.write_text(handoff(str(workspace)))
    identity(monkeypatch, "first")
    ref = publish_reference(store, current_sid="first", host="claude", scope=scope,
                            kind="handoff", workflow="alpha", relative_path="handoff.md")
    assert ref.reference_hash
    with pytest.raises(ContinuityError, match="exact current hash"):
        publish_reference(store, current_sid="first", host="claude", scope=scope,
                          kind="handoff", workflow="alpha", relative_path="handoff.md")
    identity(monkeypatch, "second")
    replaced = publish_reference(store, current_sid="second", host="claude", scope=scope,
                                 kind="handoff", workflow="alpha", relative_path="handoff.md",
                                 expect=ref.reference_hash)
    assert replaced.source_sid == "second"
    identity(monkeypatch, "first")
    with pytest.raises(ContinuityError, match="exact current hash"):
        publish_reference(store, current_sid="first", host="claude", scope=scope,
                          kind="handoff", workflow="alpha", relative_path="handoff.md",
                          expect=ref.reference_hash)
    identity(monkeypatch, "first")
    publish_reference(store, current_sid="first", host="claude", scope=scope,
                      kind="handoff", workflow="beta", relative_path="handoff.md")
    current = opened(store, "current", workspace)
    identity(monkeypatch, "current")
    ambiguous = resolve_predecessor(store, current_sid="current", host="claude", scope=scope, kind="handoff")
    assert ambiguous.status == "ambiguous" and set(ambiguous.candidate_sids) == {"first", "second"}
    selected = resolve_predecessor(store, current_sid="current", host="claude", scope=scope,
                                   kind="handoff", workflow="beta")
    assert selected.status == "found" and selected.source_sid == "first"
    assert selected.handoff_path == first.paths.handoff
    assert current.capture_state() == "captured"


def test_concurrent_same_identity_publication_has_one_cas_winner(store, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    for sid in ("left", "right"):
        opened(store, sid, workspace).paths.handoff.write_text(handoff(str(workspace)))
    barrier = threading.Barrier(2)

    def attempt(sid):
        barrier.wait()
        try:
            publish_reference(store, current_sid=sid, host="claude", scope=scope,
                              kind="handoff", workflow="same", relative_path="handoff.md")
            return "won"
        except ContinuityError as exc:
            assert "exact current hash" in str(exc)
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(attempt, ("left", "right")))
    assert sorted(outcomes) == ["conflict", "won"]
    index = read_json(store.root / "continuity" / scope_hash(scope) / "index.json")
    assert len(index["refs"]) == 1 and index["refs"][0]["native_sid"] in ("left", "right")


def test_explicit_handoff_without_pointer_and_same_session_private_read(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    private = opened(store, "private", workspace, private=True)
    private.paths.handoff.write_text(handoff(str(workspace)))
    scope = canonical_scope(f"workspace:{workspace}")
    identity(monkeypatch, "private")
    own = resolve_predecessor(store, current_sid="private", host="claude", scope=scope,
                              kind="handoff", from_session="private")
    assert own.status == "found" and own.handoff_path == private.paths.handoff
    assert own.reference_hash is None

    public = opened(store, "public", workspace)
    public.paths.handoff.write_text(handoff(str(workspace)))
    identity(monkeypatch, "private")
    other = resolve_predecessor(store, current_sid="private", host="claude", scope=scope,
                                kind="handoff", from_session="public")
    assert other.status == "found" and other.source_sid == "public" and other.reference_hash is None


def test_stale_and_symlinked_payloads_are_unavailable_and_not_fallback(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    source = opened(store, "source", workspace)
    source.paths.handoff.write_text(handoff(str(workspace)))
    identity(monkeypatch, "source")
    published = publish_reference(store, current_sid="source", host="claude", scope=scope,
                                  kind="handoff", workflow="main", relative_path="handoff.md")
    source.paths.handoff.unlink()
    opened(store, "current", workspace)
    identity(monkeypatch, "current")
    stale = resolve_predecessor(store, current_sid="current", host="claude", scope=scope, kind="handoff")
    assert stale.status == "unavailable" and stale.source_sid is None

    outside = tmp_path / "outside.md"
    outside.write_text("must not be read")
    source.paths.handoff.symlink_to(outside)
    symlinked = resolve_predecessor(store, current_sid="current", host="claude", scope=scope,
                                    kind="handoff", workflow="main")
    assert symlinked.status == "unavailable" and symlinked.source_sid is None
    assert published.reference_hash


def test_private_captured_session_cannot_publish_and_owner_directory_escape_is_rejected(store, tmp_path,
                                                                                       monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    private = opened(store, "private", workspace, private=True)
    private.paths.handoff.write_text(handoff(str(workspace)))
    identity(monkeypatch, "private")
    with pytest.raises(ContinuityError, match="private session"):
        publish_reference(store, current_sid="private", host="claude", scope=canonical_scope(f"workspace:{workspace}"),
                          kind="handoff", workflow="main", relative_path="handoff.md")

    outside = tmp_path / "outside-session"
    outside.mkdir()
    ensure_dir(store.root / "sessions")
    (store.root / "sessions" / "escaped").symlink_to(outside, target_is_directory=True)
    identity(monkeypatch, "escaped")
    with pytest.raises(ContinuityError, match="native owner path"):
        write_handoff(store, current_sid="escaped", host="claude", content=handoff())
    assert list(outside.iterdir()) == []


def test_index_bounds_and_schema_corruption_fail_closed(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    handle = opened(store, "owner", workspace)
    handle.paths.handoff.write_text(handoff(str(workspace)))
    identity(monkeypatch, "owner")
    index_dir = ensure_dir(store.root / "continuity" / scope_hash(scope))
    refs = [{"kind": "artifact", "native_sid": "owner", "relative_path": "artifacts/x",
             "workflow_selector": f"w{i}"} for i in range(256)]
    index = {"version": 1, "scope_hash": scope_hash(scope), "scope": scope,
             "refs": refs, "legacy_import_refs": []}
    atomic_write_json(index_dir / "index.json", index)
    with pytest.raises(ContinuityError, match="256 references"):
        publish_reference(store, current_sid="owner", host="claude", scope=scope,
                          kind="handoff", workflow="last", relative_path="handoff.md")
    assert len((index_dir / "index.json").read_bytes()) <= INDEX_LIMIT

    atomic_write_json(index_dir / "index.json", {**index, "scope": {"kind": "runtime", "value": "wrong"}})
    result = resolve_predecessor(store, current_sid="owner", host="claude", scope=scope, kind="handoff")
    assert result.status == "unavailable"


def test_manual_context_provider_and_capture_off_privacy_are_authoritative(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    identity(monkeypatch, "manual")
    artifact = store.session("manual").paths.artifacts / "capture.json"
    ensure_dir(artifact.parent)
    artifact.write_text("{}")
    write_context(store, current_sid="manual", host="claude", scope=scope, privacy="private")
    with pytest.raises(ContinuityError, match="artifact context provider"):
        write_context(store, current_sid="manual", host="codex", scope=scope, privacy="private")
    index_path = store.root / "continuity" / scope_hash(scope) / "index.json"
    assert not index_path.exists()
    with pytest.raises(ContinuityError):
        publish_reference(store, current_sid="manual", host="claude", scope=scope,
                          kind="artifact", workflow="private", relative_path="artifacts/capture.json")
    assert not index_path.exists()


def test_context_and_handoff_symlink_escapes_fail_closed(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    opened(store, "owner", workspace)
    identity(monkeypatch, "owner")
    outside = tmp_path / "outside.md"
    outside.write_text("outside")
    store.session("owner").paths.handoff.symlink_to(outside)
    with pytest.raises(ContinuityError, match="outside"):
        write_handoff(store, current_sid="owner", host="claude", content=handoff())
    assert outside.read_text() == "outside"


def test_fresh_current_session_discovery_is_read_only(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    sid = "fresh-current"
    identity(monkeypatch, sid)
    assert not store.session(sid).exists()

    selection = resolve_predecessor(store, current_sid=sid, host="claude",
                                    scope=canonical_scope(f"workspace:{workspace}"))

    assert selection.status == "none"
    assert not store.session(sid).exists()


def test_concurrent_handoff_writes_never_expose_torn_content(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    handle = opened(store, "writer", workspace)
    identity(monkeypatch, "writer")
    variants = [handoff(str(workspace)) + ("A" * 100_000), handoff(str(workspace)) + ("B" * 100_000)]
    barrier = threading.Barrier(2)

    def write(content):
        barrier.wait()
        return write_handoff(store, current_sid="writer", host="claude", content=content).read_text()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, variants))

    assert all(result in variants for result in results)
    assert handle.paths.handoff.read_text() in variants


def test_legacy_import_is_owner_bound_durable_and_does_not_mutate_source(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    content = handoff(str(workspace))
    legacy_v1 = f"---\ncwd: {workspace}\nschema_version: 1\n---\n\n## Old Activity\n"
    source, digest = source_file(tmp_path, legacy_v1)
    original = source.read_bytes()
    public_manual(store, "imported", "claude", scope, monkeypatch)

    result = import_legacy(store, current_sid="imported", host="claude", scope=scope,
                           workflow="legacy", source=source, source_sha256=digest,
                           decision="initial", content=content)

    handle = store.session("imported")
    assert result["status"] == "found"
    assert result["source_sid"] == "imported"
    assert result["handoff_path"] == handle.paths.handoff
    assert result["receipt_path"].is_file()
    assert result["reference_hash"]
    assert handle.paths.handoff.read_text() == content
    assert handle.paths.handoff.read_bytes() != original
    assert source.read_bytes() == original
    assert result["handoff_path"].stat().st_mode & 0o777 == 0o600
    assert result["receipt_path"].stat().st_mode & 0o777 == 0o600
    receipt = read_json(result["receipt_path"])
    assert set(receipt) == {"version", "source_identity", "source_sha256", "imported_into", "decision"}
    assert receipt["version"] == 1 and receipt["source_sha256"] == digest
    assert receipt["source_identity"] == str(source.resolve())
    assert receipt["imported_into"] == {"native_sid": "imported", "provider": "claude"}
    assert load_lifecycle(handle.paths).events == []
    index_path = store.root / "continuity" / scope_hash(scope) / "index.json"
    index = read_json(index_path)
    assert len(index["refs"]) == 1 and len(index["legacy_import_refs"]) == 1
    assert index_path.stat().st_mode & 0o777 == 0o600


def test_legacy_import_same_source_is_cross_target_idempotent(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    content = handoff(str(workspace))
    source, digest = source_file(tmp_path, content)
    public_manual(store, "first-target", "claude", scope, monkeypatch)
    first = import_legacy(store, current_sid="first-target", host="claude", scope=scope,
                          workflow="legacy", source=source, source_sha256=digest,
                          decision="initial", content=content)
    index_path = store.root / "continuity" / scope_hash(scope) / "index.json"
    before = index_path.read_bytes()
    inode = index_path.stat().st_ino

    public_manual(store, "second-target", "claude", scope, monkeypatch)
    second = import_legacy(store, current_sid="second-target", host="claude", scope=scope,
                           workflow="legacy", source=source, source_sha256=digest,
                           decision="initial", content=content)

    assert second["status"] == "already_imported"
    assert second["source_sid"] == first["source_sid"] == "first-target"
    assert second["receipt_path"] == first["receipt_path"]
    assert not store.session("second-target").paths.handoff.exists()
    assert index_path.read_bytes() == before and index_path.stat().st_ino == inode


def test_legacy_import_changed_source_requires_reimport_and_keeps_old_receipt(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    source, first_digest = source_file(tmp_path, handoff(str(workspace)))
    first_content = source.read_text()
    public_manual(store, "import-target", "claude", scope, monkeypatch)
    first = import_legacy(store, current_sid="import-target", host="claude", scope=scope,
                          workflow="legacy", source=source, source_sha256=first_digest,
                          decision="initial", content=first_content)
    old_receipt_bytes = first["receipt_path"].read_bytes()

    changed_content = handoff(str(workspace), updated="2026-11-12T12:00:00Z")
    source.write_text(changed_content)
    changed_digest = hashlib.sha256(source.read_bytes()).hexdigest()
    with pytest.raises((ContinuityError, ValueError)):
        import_legacy(store, current_sid="import-target", host="claude", scope=scope,
                      workflow="legacy", source=source, source_sha256=changed_digest,
                      decision="initial", content=changed_content)

    second = import_legacy(store, current_sid="import-target", host="claude", scope=scope,
                           workflow="legacy", source=source, source_sha256=changed_digest,
                           decision="reimport", content=changed_content,
                           expect=first["reference_hash"])

    assert second["status"] == "found"
    assert second["receipt_path"] != first["receipt_path"]
    assert first["receipt_path"].read_bytes() == old_receipt_bytes
    assert read_json(second["receipt_path"])["source_sha256"] == changed_digest
    assert store.session("import-target").paths.handoff.read_text() == changed_content
    opened(store, "later-session", workspace)
    identity(monkeypatch, "later-session")
    predecessor = continuity.resolve_predecessor(store, current_sid="later-session", host="claude",
                                                 scope=scope, kind="handoff", workflow="legacy")
    assert predecessor.status == "found" and predecessor.source_sid == "import-target"
    assert predecessor.handoff_path.read_text() == changed_content


def test_legacy_reimport_advances_pointer_and_symlink_alias_is_same_source(
        store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    source, first_digest = source_file(tmp_path, "legacy source version one\n")
    public_manual(store, "old-target", "claude", scope, monkeypatch)
    first_content = handoff(str(workspace), updated="2026-11-10T12:00:00Z")
    first = import_legacy(store, current_sid="old-target", host="claude", scope=scope,
                          workflow="legacy", source=source, source_sha256=first_digest,
                          decision="initial", content=first_content)
    old_receipt_bytes = first["receipt_path"].read_bytes()

    source.write_text("legacy source version two\n")
    second_digest = hashlib.sha256(source.read_bytes()).hexdigest()
    second_content = handoff(str(workspace), updated="2026-11-12T12:00:00Z")
    public_manual(store, "new-target", "claude", scope, monkeypatch)
    second = import_legacy(store, current_sid="new-target", host="claude", scope=scope,
                           workflow="legacy", source=source, source_sha256=second_digest,
                           decision="reimport", content=second_content,
                           expect=first["reference_hash"])

    assert second["status"] == "found" and second["source_sid"] == "new-target"
    assert first["receipt_path"].read_bytes() == old_receipt_bytes
    assert store.session("old-target").paths.handoff.read_text() == first_content
    opened(store, "later-session", workspace)
    identity(monkeypatch, "later-session")
    predecessor = continuity.resolve_predecessor(store, current_sid="later-session", host="claude",
                                                 scope=scope, kind="handoff", workflow="legacy")
    assert predecessor.status == "found" and predecessor.source_sid == "new-target"
    assert predecessor.handoff_path.read_text() == second_content

    alias = tmp_path / "legacy-alias.md"
    alias.symlink_to(source)
    public_manual(store, "alias-target", "claude", scope, monkeypatch)
    alias_result = import_legacy(store, current_sid="alias-target", host="claude", scope=scope,
                                 workflow="legacy", source=alias, source_sha256=second_digest,
                                 decision="initial", content=second_content)
    assert alias_result["status"] == "already_imported"
    assert alias_result["source_sid"] == "new-target"
    assert not store.session("alias-target").paths.handoff.exists()


def test_reimport_write_failures_keep_old_authority_and_retry_without_duplicate_refs(
        store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    source, first_digest = source_file(tmp_path, "legacy source version one\n")
    public_manual(store, "stable-target", "claude", scope, monkeypatch)
    first_content = handoff(str(workspace), updated="2026-11-10T12:00:00Z")
    first = import_legacy(store, current_sid="stable-target", host="claude", scope=scope,
                          workflow="legacy", source=source, source_sha256=first_digest,
                          decision="initial", content=first_content)
    old_receipt = first["receipt_path"]
    old_receipt_bytes = old_receipt.read_bytes()
    index_path = store.root / "continuity" / scope_hash(scope) / "index.json"
    old_index_bytes = index_path.read_bytes()

    source.write_text("legacy source version two\n")
    second_digest = hashlib.sha256(source.read_bytes()).hexdigest()
    second_content = handoff(str(workspace), updated="2026-11-12T12:00:00Z")
    original_text = continuity.atomic_write_text

    def fail_handoff(path, text, *args, **kwargs):
        if path.name == "handoff.md":
            raise OSError("injected reimport handoff failure")
        return original_text(path, text, *args, **kwargs)

    with monkeypatch.context() as patcher:
        patcher.setattr(continuity, "atomic_write_text", fail_handoff)
        with pytest.raises(OSError):
            import_legacy(store, current_sid="stable-target", host="claude", scope=scope,
                          workflow="legacy", source=source, source_sha256=second_digest,
                          decision="reimport", content=second_content,
                          expect=first["reference_hash"])
    orphan_receipts = list(store.session("stable-target").paths.artifacts.glob("imports/**/*.json"))
    assert len(orphan_receipts) == 2
    new_receipt = next(path for path in orphan_receipts if path != old_receipt)
    assert old_receipt.read_bytes() == old_receipt_bytes
    assert index_path.read_bytes() == old_index_bytes
    assert store.session("stable-target").paths.handoff.read_text() == first_content

    def fail_index(path, text, *args, **kwargs):
        if path.name == "index.json":
            raise OSError("injected reimport index failure")
        return original_text(path, text, *args, **kwargs)

    with monkeypatch.context() as patcher:
        patcher.setattr(continuity, "atomic_write_text", fail_index)
        with pytest.raises(OSError):
            import_legacy(store, current_sid="stable-target", host="claude", scope=scope,
                          workflow="legacy", source=source, source_sha256=second_digest,
                          decision="reimport", content=second_content,
                          expect=first["reference_hash"])
    assert old_receipt.read_bytes() == old_receipt_bytes
    assert new_receipt.is_file()
    assert index_path.read_bytes() == old_index_bytes
    assert store.session("stable-target").paths.handoff.read_text() == second_content

    retried = import_legacy(store, current_sid="stable-target", host="claude", scope=scope,
                            workflow="legacy", source=source, source_sha256=second_digest,
                            decision="reimport", content=second_content,
                            expect=first["reference_hash"])
    final_index = read_json(index_path)
    assert retried["status"] == "found"
    assert old_receipt.read_bytes() == old_receipt_bytes
    assert new_receipt.is_file() and retried["receipt_path"] == new_receipt
    assert len(final_index["refs"]) == 1 and len(final_index["legacy_import_refs"]) == 1


def test_legacy_import_rejects_wrong_digest_and_sources_inside_store_before_target_creation(
        store, tmp_path, monkeypatch):
    outside, digest = source_file(tmp_path, handoff())
    with pytest.raises((ContinuityError, ValueError)):
        import_legacy(store, current_sid="digest-target", host="claude", scope="runtime:build",
                      workflow="legacy", source=outside, source_sha256="0" * 64,
                      decision="initial", content=outside.read_text())
    assert not store.session("digest-target").exists()

    inside = store.root / "legacy.md"
    ensure_dir(inside.parent)
    inside.write_text(handoff())
    inside_digest = hashlib.sha256(inside.read_bytes()).hexdigest()
    with pytest.raises((ContinuityError, ValueError)):
        import_legacy(store, current_sid="inside-target", host="claude", scope="runtime:build",
                      workflow="legacy", source=inside, source_sha256=inside_digest,
                      decision="initial", content=inside.read_text())
    assert not store.session("inside-target").exists()


def test_legacy_import_fails_closed_on_missing_or_corrupt_indexed_receipt(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    source, digest = source_file(tmp_path, handoff(str(workspace)))
    content = source.read_text()
    public_manual(store, "receipt-target", "claude", scope, monkeypatch)
    first = import_legacy(store, current_sid="receipt-target", host="claude", scope=scope,
                          workflow="legacy", source=source, source_sha256=digest,
                          decision="initial", content=content)
    receipt = first["receipt_path"]
    index_path = store.root / "continuity" / scope_hash(scope) / "index.json"
    index_before = index_path.read_bytes()

    receipt.unlink()
    with pytest.raises((ContinuityError, ValueError, OSError)):
        import_legacy(store, current_sid="receipt-target", host="claude", scope=scope,
                      workflow="legacy", source=source, source_sha256=digest,
                      decision="initial", content=content)
    assert index_path.read_bytes() == index_before
    receipt.write_text("{malformed")
    with pytest.raises((ContinuityError, ValueError, OSError)):
        import_legacy(store, current_sid="receipt-target", host="claude", scope=scope,
                      workflow="legacy", source=source, source_sha256=digest,
                      decision="initial", content=content)
    assert index_path.read_bytes() == index_before


def test_legacy_import_retries_receipt_handoff_and_index_write_failures(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    source, digest = source_file(tmp_path, handoff(str(workspace)))
    content = source.read_text()
    public_manual(store, "retry-target", "claude", scope, monkeypatch)
    original_json = continuity.atomic_write_json
    original_text = continuity.atomic_write_text

    def fail_receipt(path, *args, **kwargs):
        if "imports" in path.parts:
            raise OSError("injected receipt write failure")
        return original_json(path, *args, **kwargs)

    with monkeypatch.context() as patcher:
        patcher.setattr(continuity, "atomic_write_json", fail_receipt)
        with pytest.raises(OSError):
            import_legacy(store, current_sid="retry-target", host="claude", scope=scope,
                          workflow="legacy", source=source, source_sha256=digest,
                          decision="initial", content=content)
    target = store.session("retry-target")
    assert not target.paths.handoff.exists()
    assert not list(target.paths.artifacts.glob("imports/**/*.json"))

    def fail_handoff(path, text, *args, **kwargs):
        if path.name == "handoff.md":
            raise OSError("injected handoff write failure")
        return original_text(path, text, *args, **kwargs)

    with monkeypatch.context() as patcher:
        patcher.setattr(continuity, "atomic_write_text", fail_handoff)
        with pytest.raises(OSError):
            import_legacy(store, current_sid="retry-target", host="claude", scope=scope,
                          workflow="legacy", source=source, source_sha256=digest,
                          decision="initial", content=content)
    receipt_files = list(target.paths.artifacts.glob("imports/**/*.json"))
    assert len(receipt_files) == 1 and not target.paths.handoff.exists()

    def fail_index(path, text, *args, **kwargs):
        if path.name == "index.json":
            raise OSError("injected index write failure")
        return original_text(path, text, *args, **kwargs)

    with monkeypatch.context() as patcher:
        patcher.setattr(continuity, "atomic_write_text", fail_index)
        with pytest.raises(OSError):
            import_legacy(store, current_sid="retry-target", host="claude", scope=scope,
                          workflow="legacy", source=source, source_sha256=digest,
                          decision="initial", content=content)
    assert target.paths.handoff.read_text() == content
    index_path = store.root / "continuity" / scope_hash(scope) / "index.json"
    assert not index_path.exists()

    result = import_legacy(store, current_sid="retry-target", host="claude", scope=scope,
                           workflow="legacy", source=source, source_sha256=digest,
                           decision="initial", content=content)
    assert result["status"] == "found"
    assert len(list(target.paths.artifacts.glob("imports/**/*.json"))) == 1
    assert len(read_json(index_path)["legacy_import_refs"]) == 1


def test_legacy_import_conflicts_with_canonical_pointer_without_receipt(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    source, digest = source_file(tmp_path, handoff(str(workspace)))
    owner = opened(store, "existing-owner", workspace)
    owner.paths.handoff.write_text(handoff(str(workspace)))
    identity(monkeypatch, "existing-owner")
    publish_reference(store, current_sid="existing-owner", host="claude", scope=scope,
                      kind="handoff", workflow="legacy", relative_path="handoff.md")
    public_manual(store, "new-target", "claude", scope, monkeypatch)

    with pytest.raises((ContinuityError, ValueError)):
        import_legacy(store, current_sid="new-target", host="claude", scope=scope,
                      workflow="legacy", source=source, source_sha256=digest,
                      decision="initial", content=source.read_text())
    assert not store.session("new-target").paths.handoff.exists()


def test_legacy_initial_import_preserves_a_different_owned_handoff(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    source, digest = source_file(tmp_path, "legacy-v1 input\n")
    public_manual(store, "occupied-target", "claude", scope, monkeypatch)
    target = store.session("occupied-target")
    existing = handoff(str(workspace), updated="2026-11-10T12:00:00Z")
    target.paths.handoff.write_text(existing)

    with pytest.raises((ContinuityError, ValueError)):
        import_legacy(store, current_sid="occupied-target", host="claude", scope=scope,
                      workflow="legacy", source=source, source_sha256=digest,
                      decision="initial", content=handoff(str(workspace)))

    assert target.paths.handoff.read_text() == existing
    assert not list(target.paths.artifacts.glob("imports/**/*.json"))


def test_private_legacy_import_stays_local_and_concurrent_import_has_one_winner(
        store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    scope = canonical_scope(f"workspace:{workspace}")
    source, digest = source_file(tmp_path, handoff(str(workspace)))
    private = opened(store, "private-import", workspace, private=True)
    private.paths.handoff.unlink(missing_ok=True)
    identity(monkeypatch, "private-import")
    local = import_legacy(store, current_sid="private-import", host="claude", scope=scope,
                          workflow="private", source=source, source_sha256=digest,
                          decision="initial", content=source.read_text())
    assert local["status"] == "found" and local["handoff_path"].is_file()
    index_path = store.root / "continuity" / scope_hash(scope) / "index.json"
    assert not index_path.exists()

    for sid in ("race-one", "race-two"):
        public_manual(store, sid, "claude", scope, monkeypatch)
    monkeypatch.delenv("CLAUDE_SESSION_ID", raising=False)
    barrier = threading.Barrier(2)

    def attempt(sid):
        barrier.wait()
        return import_legacy(store, current_sid=sid, host="claude", scope=scope,
                             workflow="concurrent", source=source, source_sha256=digest,
                             decision="initial", content=source.read_text())["status"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(attempt, ("race-one", "race-two")))
    assert sorted(statuses) == ["already_imported", "found"]
    assert sum(store.session(sid).paths.handoff.exists() for sid in ("race-one", "race-two")) == 1


def index_file(store, workspace: Path) -> Path:
    return store.root / "continuity" / scope_hash(canonical_scope(f"workspace:{workspace}")) / "index.json"


def indexed(store, monkeypatch, sid: str, workspace: Path, *, kind: str = "handoff", workflow: str = "session",
            expect: str | None = None):
    """A captured session with one entry of its own in the workspace's index, as a publish leaves it."""
    handle = opened(store, sid, workspace)
    relative = "handoff.md" if kind == "handoff" else "artifacts/plan.md"
    ensure_dir((handle.paths.dir / relative).parent)
    (handle.paths.dir / relative).write_text(handoff(str(workspace)))
    identity(monkeypatch, sid)
    publish_reference(store, current_sid=sid, host="claude", scope=f"workspace:{workspace}", kind=kind,
                      workflow=workflow, relative_path=relative, expect=expect)
    return handle


def initial_import(store, monkeypatch, sid: str, workspace: Path, source: Path) -> dict:
    """What an automatic resume runs when nothing resolves: the project file, with no decision from the user."""
    opened(store, sid, workspace)
    identity(monkeypatch, sid)
    return import_legacy(store, current_sid=sid, host="claude", scope=f"workspace:{workspace}", workflow="session",
                         source=source, source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                         decision="initial", content=source.read_text())


def resolved(store, monkeypatch, sid: str, workspace: Path, *, kind: str = "handoff", from_session: str | None = None):
    identity(monkeypatch, sid)
    return resolve_predecessor(store, current_sid=sid, host="claude", scope=f"workspace:{workspace}", kind=kind,
                               from_session=from_session)


@pytest.mark.parametrize("kind", ["handoff", "artifact"])
def test_a_reference_is_left_out_while_its_session_is_marked_private(store, tmp_path, monkeypatch, kind):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    owner = indexed(store, monkeypatch, "quiet-owner", workspace, kind=kind)
    before = index_file(store, workspace).read_bytes()
    opened(store, "next", workspace)

    owner.set_private(True)
    left_out = resolved(store, monkeypatch, "next", workspace, kind=kind)
    explicit = resolved(store, monkeypatch, "next", workspace, kind=kind, from_session="quiet-owner")

    assert left_out.status == "none" and "marked private" in left_out.reason
    assert "quiet-owner" not in repr(left_out)
    assert explicit.status == "unavailable" and "quiet-owner" not in repr(explicit)

    owner.set_private(False)
    again = resolved(store, monkeypatch, "next", workspace, kind=kind)
    assert (again.status, again.source_sid, again.reason) == ("found", "quiet-owner", None)
    assert index_file(store, workspace).read_bytes() == before  # resolution only reads


def test_a_public_reference_is_found_beside_a_private_sessions_own(store, tmp_path, monkeypatch):
    """The answer says that something was left out, so what it found is not taken for the latest save."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    owner = indexed(store, monkeypatch, "quiet-owner", workspace)
    indexed(store, monkeypatch, "colleague", workspace, workflow="release")
    owner.set_private(True)
    opened(store, "next", workspace)

    selected = resolved(store, monkeypatch, "next", workspace)

    assert (selected.status, selected.source_sid) == ("found", "colleague")
    assert selected.candidate_sids == ("colleague",) and "marked private" in selected.reason


def test_an_import_receipt_of_a_private_session_does_not_hide_a_newer_reference(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    project_file, _ = source_file(tmp_path, handoff(str(workspace)))
    first = initial_import(store, monkeypatch, "quiet-owner", workspace, project_file)
    indexed(store, monkeypatch, "newer", workspace, expect=first["reference_hash"])
    store.session("quiet-owner").set_private(True)
    opened(store, "next", workspace)

    selected = resolved(store, monkeypatch, "next", workspace)

    assert (selected.status, selected.source_sid, selected.reason) == ("found", "newer", None)


def test_the_next_save_clears_a_reference_and_a_receipt_of_two_private_sessions(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    project_file, _ = source_file(tmp_path, handoff(str(workspace)))
    first = initial_import(store, monkeypatch, "quiet-importer", workspace, project_file)
    indexed(store, monkeypatch, "quiet-owner", workspace, expect=first["reference_hash"])
    for sid in ("quiet-importer", "quiet-owner"):
        store.session(sid).set_private(True)
    opened(store, "current", workspace)
    left_out = resolved(store, monkeypatch, "current", workspace)
    assert left_out.status == "none" and "marked private" in left_out.reason and "quiet-" not in repr(left_out)
    write_handoff(store, current_sid="current", host="claude", content=handoff(str(workspace)))

    outcome = continuity.publish_handoff(store, current_sid="current", host="claude")

    assert (outcome["status"], outcome["source_sid"]) == ("published", "current")
    index = read_json(index_file(store, workspace))
    assert [ref["native_sid"] for ref in index["refs"]] == ["current"] and index["legacy_import_refs"] == []


def test_publish_takes_over_a_private_sessions_reference_without_its_hash(store, tmp_path, monkeypatch):
    """No resolver gives that hash out. A wrong one is still refused."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    indexed(store, monkeypatch, "quiet-owner", workspace).set_private(True)

    with pytest.raises(ContinuityError, match="exact current hash"):
        indexed(store, monkeypatch, "wrong-hash", workspace, expect="0" * 64)
    indexed(store, monkeypatch, "current", workspace)

    assert [ref["native_sid"] for ref in read_json(index_file(store, workspace))["refs"]] == ["current"]


@pytest.mark.parametrize("beside", ["its own receipt", "an older receipt", "a private older receipt",
                                    "an artifact reference"])
def test_an_initial_import_follows_a_session_marked_private(store, tmp_path, monkeypatch, beside):
    """No other handoff reference stands, so the project file is the predecessor, whatever else the index holds."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    project_file, _ = source_file(tmp_path, handoff(str(workspace)))
    if beside == "its own receipt":
        initial_import(store, monkeypatch, "quiet-owner", workspace, project_file)
    elif beside in ("an older receipt", "a private older receipt"):
        older = initial_import(store, monkeypatch, "older", workspace, project_file)
        indexed(store, monkeypatch, "quiet-owner", workspace, expect=older["reference_hash"])
        store.session("older").set_private(beside == "a private older receipt")
    else:
        indexed(store, monkeypatch, "builder", workspace, kind="artifact", workflow="plan")
        indexed(store, monkeypatch, "quiet-owner", workspace)
    store.session("quiet-owner").set_private(True)
    project_file.write_text(handoff(str(workspace), updated="2026-11-12T12:00:00Z"))  # its last save, copied there

    imported = initial_import(store, monkeypatch, "next", workspace, project_file)

    assert (imported["status"], imported["source_sid"]) == ("found", "next")
    index = read_json(index_file(store, workspace))
    kept = {("artifact", "builder")} if beside == "an artifact reference" else set()
    assert {(ref["kind"], ref["native_sid"]) for ref in index["refs"]} == {("handoff", "next")} | kept
    assert [ref["receipt_native_sid"] for ref in index["legacy_import_refs"]] == ["next"]


def test_an_initial_import_stays_off_while_a_public_handoff_reference_stands(store, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    project_file, _ = source_file(tmp_path, handoff(str(workspace)))
    owner = indexed(store, monkeypatch, "quiet-owner", workspace)
    indexed(store, monkeypatch, "colleague", workspace, workflow="release")
    owner.set_private(True)
    before = index_file(store, workspace).read_bytes()

    with pytest.raises(ContinuityError, match="automatic legacy import is disabled"):
        initial_import(store, monkeypatch, "next", workspace, project_file)

    assert index_file(store, workspace).read_bytes() == before
    assert not store.session("next").paths.handoff.exists()


@pytest.mark.parametrize("damage", ["missing", "unreadable"])
@pytest.mark.parametrize("entry", ["reference", "receipt"])
def test_an_owner_that_cannot_be_read_still_stops_resolution_and_import(store, tmp_path, monkeypatch, entry, damage):
    """The private mark counts only where the owner's own log can be read: nothing is left out on a guess."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    project_file, _ = source_file(tmp_path, handoff(str(workspace)))
    first = initial_import(store, monkeypatch, "owner", workspace, project_file)
    if entry == "receipt":
        indexed(store, monkeypatch, "newer", workspace, expect=first["reference_hash"])
    owner = store.session("owner")
    owner.set_private(True)
    if damage == "missing":
        shutil.rmtree(owner.paths.dir)
    else:
        with owner.paths.lifecycle.open("a") as log:
            log.write("not an event\n")
    before = index_file(store, workspace).read_bytes()
    opened(store, "next", workspace)

    assert resolved(store, monkeypatch, "next", workspace).status == "unavailable"
    with pytest.raises((ContinuityError, OSError)):
        initial_import(store, monkeypatch, "importer", workspace, project_file)
    assert index_file(store, workspace).read_bytes() == before


def test_explicit_artifact_owner_can_read_unpublished_private_manual_plan(store, monkeypatch):
    identity(monkeypatch, "manual")
    artifact = store.session("manual").paths.artifacts / "plan.md"
    ensure_dir(artifact.parent)
    artifact.write_text("private canonical plan")
    write_context(store, current_sid="manual", host="claude", scope="runtime:task", privacy="private")
    before = {p.relative_to(store.root): p.read_bytes() for p in store.root.rglob("*") if p.is_file()}
    selected = continuity.selected_artifact(store, current_sid="manual", host="claude",
                                           scope="runtime:task", from_session="manual", path=artifact)
    assert selected.status == "found" and selected.artifact_path == artifact
    assert not store.session("manual").paths.lifecycle.exists()
    assert not (store.root / "continuity").exists()
    assert before == {p.relative_to(store.root): p.read_bytes() for p in store.root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("privacy", ["public", "private", "unknown", "wrong-scope", "corrupt", "partial"])
def test_explicit_prior_artifact_requires_public_scope_without_pointer(store, monkeypatch, privacy):
    scope = "runtime:task"
    artifact = store.session("prior").paths.artifacts / "plan.md"
    ensure_dir(artifact.parent)
    artifact.write_text("selected plan")
    if privacy != "unknown":
        identity(monkeypatch, "prior")
        write_context(store, current_sid="prior", host="claude",
                      scope="runtime:other" if privacy == "wrong-scope" else scope,
                      privacy="private" if privacy == "private" else "public")
    if privacy == "corrupt":
        (store.session("prior").paths.dir / CONTEXT_PATH).write_text("broken")
    if privacy == "partial":
        store.session("prior").paths.lifecycle.write_text("{broken\n")
    identity(monkeypatch, "current")
    selected = continuity.selected_artifact(store, current_sid="current", host="claude", scope=scope,
                                           from_session="prior", path=artifact)
    assert selected.status == ("found" if privacy == "public" else "unavailable")
    assert selected.artifact_path == (artifact if privacy == "public" else None)
    assert not (store.root / "continuity").exists()
    assert not store.session("current").paths.dir.exists()


def test_explicit_artifact_rejects_escape_conflicting_owner_and_loop(store, tmp_path, monkeypatch):
    identity(monkeypatch, "owner")
    artifacts = store.session("owner").paths.artifacts
    ensure_dir(artifacts)
    external = tmp_path / "external.md"
    external.write_text("outside")
    (artifacts / "escape.md").symlink_to(external)
    (artifacts / "loop.md").symlink_to(artifacts / "loop.md")
    (artifacts / "plan.md").write_text("canonical")
    for path in (artifacts / "escape.md", artifacts / "loop.md", Path("relative.md"), artifacts):
        result = continuity.selected_artifact(store, current_sid="owner", host="claude",
                                             scope="runtime:task", from_session="owner", path=path)
        assert result.status == "unavailable" and result.artifact_path is None
    identity(monkeypatch, "other")
    result = continuity.selected_artifact(store, current_sid="owner", host="claude",
                                         scope="runtime:task", from_session="owner", path=artifacts / "plan.md")
    assert result.status == "unavailable" and result.artifact_path is None


def test_explicit_artifact_cli_requires_source_and_rejects_workflow(store, monkeypatch, capsys):
    import json

    from claudna.session_store.cli import main

    identity(monkeypatch, "owner", "codex")
    artifact = store.session("owner").paths.artifacts / "plan.md"
    ensure_dir(artifact.parent)
    artifact.write_text("selected plan")
    args = ["continuity", "artifact-path", "--root", str(store.root), "--session", "owner",
            "--host", "codex", "--scope", "runtime:task", "--path", str(artifact), "--json"]
    assert main(args) == 2
    assert json.loads(capsys.readouterr().out)["artifact_path"] is None
    assert main(args + ["--from-session", "owner", "--workflow", "plan"]) == 2
    assert json.loads(capsys.readouterr().out)["artifact_path"] is None
    assert main(args + ["--from-session", "owner"]) == 0
    assert json.loads(capsys.readouterr().out)["artifact_path"] == str(artifact)



@pytest.fixture
def tracked_review_workspace(tmp_path):
    workspace = tmp_path / "worktree"
    workspace.mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(workspace), *args])

    git("init", "-q")
    tracked = workspace / "tracked.bin"
    tracked.write_bytes(b"\x00base\n")
    git("add", "tracked.bin")
    git("-c", "user.email=fixture@example.invalid", "-c", "user.name=Fixture", "commit", "-qm", "base")
    base = git("rev-parse", "HEAD").decode().strip()
    tracked.write_bytes(b"\x00reviewed\n")
    git("add", "tracked.bin")
    return workspace, tracked, base, git


def _session_cli(*args, data=None, env=None):
    return subprocess.run(
        [sys.executable, "-B", str(Path(__file__).resolve().parents[1] / "lib/claudna/session_store"), *args],
        input=data, env=env, capture_output=True, check=False,
    )


def test_reusable_review_detects_same_head_staged_input(tracked_review_workspace):
    workspace, tracked, base, git = tracked_review_workspace
    baseline = os.environ.get("CLAUDNA_REVIEW_REGRESSION_BASELINE") == "1"

    def review_input():
        if baseline:
            return git("diff")
        result = _session_cli("review-snapshot", "capture", "--worktree", str(workspace), "--base", base)
        assert result.returncode == 0, result.stderr.decode()
        return result.stdout

    previous = hashlib.sha256(review_input()).hexdigest()
    tracked.write_bytes(b"\x00changed\n")
    git("add", "tracked.bin")
    current = hashlib.sha256(review_input()).hexdigest()
    assert git("rev-parse", "HEAD").decode().strip() == base
    assert previous != current, f"same HEAD staged-input change was invisible: {previous} == {current}"
    compared = _session_cli("review-snapshot", "compare", "--worktree", str(workspace), "--base", base,
                            "--sha256", previous)
    assert compared.returncode == 1
    assert b"stale" in compared.stderr


def test_scoped_review_resume_fixture_preserves_unknown_effect(store, tmp_path, tracked_review_workspace):
    from claudna.session_store import boundaries

    workspace, tracked, base, git = tracked_review_workspace
    env = {**os.environ, "CLAUDNA_STATE_DIR": str(store.root), "CLAUDNA_HANDOFF_LEGACY_COPY": "0"}
    env.pop("CLAUDE_SESSION_ID", None)
    env.pop("CODEX_SESSION_ID", None)
    env.pop("CODEX_THREAD_ID", None)
    claude, codex, private = "claude-owner", "codex-reader", "private-owner"
    claude_env = {**env, "CLAUDE_SESSION_ID": claude}
    codex_env = {**env, "CODEX_THREAD_ID": codex}
    scope = f"workspace:{workspace}"
    for sid, provider, identity_env in ((claude, "claude", claude_env), (codex, "codex", codex_env),
                                        (private, "claude", {**env, "CLAUDE_SESSION_ID": private})):
        transcript = tmp_path / f"{sid}.jsonl"
        transcript.touch()
        boundaries.handle("SessionStart", {"session_id": sid, "cwd": str(workspace), "source": "startup",
                                           "transcript_path": str(transcript)},
                          store=store, env=identity_env, host=boundaries.HOSTS[provider])
        assert store.session(sid).capture_state() == "captured"
    store.session(private).set_private(True)

    def review(action, *args, data=None):
        return _session_cli("review-snapshot", action, "--worktree", str(workspace), "--base", base, *args,
                            data=data, env=env)

    def artifact(sid, path, digest, *, reader=codex, host="codex", identity_env=codex_env):
        return _session_cli("continuity", "artifact-read", "--session", reader, "--host", host, "--scope", scope,
                            "--from-session", sid, "--path", str(path), "--sha256", digest, env=identity_env)

    # Simulated earlier effect. Nothing after this point has an effect-dispatch path.
    dispatches = tmp_path / "dispatches"
    dispatches.write_text("action-fixture-1 attempted\n")
    effect_before = dispatches.read_bytes()

    captured = review("capture")
    assert captured.returncode == 0, captured.stderr.decode()
    snapshot_bytes = captured.stdout
    snapshot_sha = hashlib.sha256(snapshot_bytes).hexdigest()
    plan = b"# Selected synthetic plan\n"
    plan_sha = hashlib.sha256(plan).hexdigest()
    simulated_wait = b"synthetic completed wait for agent-fixture-1"
    wait_sha = hashlib.sha256(simulated_wait).hexdigest()
    parent_acceptance = json.dumps({
        "format": 1, "snapshot_sha256": snapshot_sha, "plan_sha256": plan_sha, "base": base, "host": "claude",
        "spawn_id": "agent-fixture-1", "completed_wait_id": "agent-fixture-1", "verdict": "accepted",
        "reviewer_snapshot_sha256": snapshot_sha, "reviewer_plan_sha256": plan_sha,
        "role_sha256": hashlib.sha256(b"fixture role").hexdigest(),
        "completed_wait_sha256": wait_sha,
        "findings": [], "verification_limits": ["synthetic reviewer receipt"],
    }).encode()
    receipt_sha = hashlib.sha256(parent_acceptance).hexdigest()
    owner_artifacts = ensure_dir(store.session(claude).paths.artifacts)
    snapshot_path = owner_artifacts / "snapshot.json"
    plan_path = owner_artifacts / "plan.md"
    receipt_path = owner_artifacts / "acceptance.json"
    wait_path = owner_artifacts / "wait.txt"
    for path, data in ((snapshot_path, snapshot_bytes), (plan_path, plan), (receipt_path, parent_acceptance),
                       (wait_path, simulated_wait)):
        path.write_bytes(data)
    private_artifact = ensure_dir(store.session(private).paths.artifacts) / "plan.md"
    private_artifact.write_bytes(plan)
    work_record = json.dumps({
        "plan_path": str(plan_path), "plan_sha256": plan_sha, "snapshot_sha256": snapshot_sha,
        "acceptance_path": str(receipt_path), "acceptance_sha256": receipt_sha,
        "action": {"id": "action-fixture-1", "status": "unknown", "next": "readback"},
    }).encode()
    work_record_path = owner_artifacts / "work-record.json"
    work_record_path.write_bytes(work_record)
    work_record_sha = hashlib.sha256(work_record).hexdigest()
    marker = (f"{continuity.WORKFLOW_EVIDENCE_HEADING}\n"
              f"Selected {claude} {work_record_path} at {work_record_sha}.\n\n")
    content = (handoff(str(workspace), workflow_section=marker)
               + "## Next Steps\n"
               + "".join(f"- 2026-11-11T12:00:00Z — ordinary phase {n}\n" for n in range(12)))
    written = _session_cli("handoff-write", "--session", claude, "--host", "claude", "--json",
                           data=content.encode(), env=claude_env)
    assert written.returncode == 0, written.stderr.decode()
    assert json.loads(written.stdout)["publish"]["status"] == "published"

    resolved = _session_cli("continuity", "resolve", "--session", codex, "--host", "codex", "--scope", scope,
                            "--kind", "handoff", "--workflow", "session", "--json", env=codex_env)
    assert resolved.returncode == 0, resolved.stdout
    handoff_selection = json.loads(resolved.stdout)
    assert handoff_selection["source_sid"] == claude
    assert Path(handoff_selection["handoff_path"]).read_text() == content
    assert artifact(claude, work_record_path, work_record_sha).stdout == work_record
    assert artifact(claude, plan_path, plan_sha).stdout == plan
    alternate_root = store.root / ".." / store.root.name
    assert str(alternate_root) != str(store.root)
    assert artifact(claude, plan_path, plan_sha,
                    identity_env={**codex_env, "CLAUDNA_STATE_DIR": str(alternate_root)}).stdout == plan
    assert artifact(claude, snapshot_path, snapshot_sha).stdout == snapshot_bytes
    receipt = artifact(claude, receipt_path, receipt_sha)
    assert receipt.stdout == parent_acceptance
    assert artifact(claude, wait_path, wait_sha).stdout == simulated_wait
    verify_args = ("--sha256", snapshot_sha, "--plan-sha256", plan_sha, "--wait-sha256", wait_sha,
                   "--receipt-sha256", receipt_sha)
    assert review("verify", *verify_args, data=receipt.stdout).stdout == b"matched\n"
    for constant in (b"NaN", b"Infinity", b"-Infinity"):
        malformed = parent_acceptance.replace(b'"findings": []', b'"findings": [' + constant + b']')
        result = review("verify", *verify_args[:-1], hashlib.sha256(malformed).hexdigest(), data=malformed)
        assert result.returncode == 2 and not result.stdout
        assert b"nonstandard JSON constant" in result.stderr
    wrong_wait = parent_acceptance.replace(b'"completed_wait_id": "agent-fixture-1"',
                                           b'"completed_wait_id": "unrelated-agent"')
    verify_wrong_wait = (*verify_args[:-1], hashlib.sha256(wrong_wait).hexdigest())
    assert review("verify", *verify_wrong_wait, data=wrong_wait).returncode == 2
    assert review("verify", *verify_args, data=wrong_wait).returncode == 2
    mismatched_wait_bytes = (*verify_args[:5], "1" * 64, *verify_args[6:])
    assert review("verify", *mismatched_wait_bytes, data=parent_acceptance).returncode == 2

    mismatch = artifact(claude, plan_path, "0" * 64)
    missing = artifact(claude, plan_path.with_name("absent.md"), plan_sha)
    assert mismatch.returncode == missing.returncode == 2
    assert not mismatch.stdout and not missing.stdout
    denied = artifact(private, private_artifact, plan_sha)
    assert denied.returncode == 2 and not denied.stdout and b"private" in denied.stderr
    assert artifact(private, private_artifact, plan_sha, reader=private, host="claude",
                    identity_env={**env, "CLAUDE_SESSION_ID": private}).stdout == plan

    tracked.write_bytes(b"\x00changed\n")
    git("add", "tracked.bin")
    assert git("rev-parse", "HEAD").decode().strip() == base
    assert review("verify", *verify_args, data=receipt.stdout).returncode == 1

    tracked.write_bytes(b"\x00unstaged\n")
    row, = json.loads(review("capture").stdout)["paths"]
    assert row["worktree"]["base64"] == "AHVuc3RhZ2VkCg=="
    (workspace / "untracked.txt").touch()
    unavailable = review("capture")
    assert unavailable.returncode == 2 and not unavailable.stdout and b"untracked" in unavailable.stderr
    assert dispatches.read_bytes() == effect_before



def test_review_snapshot_refuses_incomplete_git_inputs(tracked_review_workspace, monkeypatch):
    from claudna.session_store import review_snapshot

    workspace, tracked, base, git = tracked_review_workspace
    git("update-index", "--assume-unchanged", "tracked.bin")
    with pytest.raises(ValueError, match="assume-unchanged"):
        review_snapshot.capture(workspace, base)
    git("update-index", "--no-assume-unchanged", "tracked.bin")
    git("update-index", "--skip-worktree", "tracked.bin")
    with pytest.raises(ValueError, match="skip-worktree"):
        review_snapshot.capture(workspace, base)
    git("update-index", "--no-skip-worktree", "tracked.bin")
    intent = workspace / "intent.txt"
    intent.write_text("staged only as an intent")
    git("add", "--intent-to-add", "intent.txt")
    with pytest.raises(ValueError, match="intent-to-add"):
        review_snapshot.capture(workspace, base)
    git("reset", "--", "intent.txt")
    intent.unlink()
    monkeypatch.setattr(review_snapshot, "SCAN_LIMIT", len(tracked.read_bytes()) - 1)
    with pytest.raises(ValueError, match="bytes scanned"):
        review_snapshot.capture(workspace, base)



@pytest.mark.parametrize("payload, message", [
    (b'{"snapshot_sha256": "first", "snapshot_sha256": "second"}', b"repeats a JSON key"),
    (b'{"findings": [{"decision": true, "decision": false}]}', b"repeats a JSON key"),
    (b"[" * 3000 + b"0" + b"]" * 3000, b"nested too deeply"),
], ids=["duplicate-top", "duplicate-nested", "deep-json"])
def test_review_snapshot_rejects_ambiguous_or_nested_acceptance(tmp_path, payload, message):
    expected = "a" * 64
    result = _session_cli(
        "review-snapshot", "verify", "--worktree", str(tmp_path), "--base", "b" * 40,
        "--sha256", expected, "--plan-sha256", expected, "--wait-sha256", expected,
        "--receipt-sha256", hashlib.sha256(payload).hexdigest(), data=payload,
    )
    assert result.returncode == 2 and not result.stdout
    assert message in result.stderr and b"Traceback" not in result.stderr


@pytest.mark.parametrize("owner_kind", ["captured", "capture-off", "private-context", "captured-private"])
def test_active_workflow_evidence_never_enters_legacy_copy(store, tmp_path, owner_kind):
    workspace = tmp_path / "worktree"
    legacy = workspace / ".claude" / "session.md"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("existing project compatibility copy\n")
    original = legacy.read_bytes()
    initial_sid = f"first-{owner_kind}"
    later_sid = f"later-{owner_kind}"
    marker = (f"{continuity.WORKFLOW_EVIDENCE_HEADING}\n"
              f"Selected {initial_sid} /session-only/unresolved-job-42.json with SHA-256 {'a' * 64}.\n")
    now = "2026-11-11T12:00:00Z"
    content = (handoff(str(workspace), workflow_section=marker + "\n") + "\n## Next Steps\n"
               + "".join(f"- {now} — completed phase {idx}\n" for idx in range(12)))
    for sid in (initial_sid, later_sid):
        env = {**os.environ, "CLAUDNA_STATE_DIR": str(store.root), "CLAUDE_SESSION_ID": sid,
               "CLAUDNA_HANDOFF_LEGACY_COPY": "1"}
        if owner_kind.startswith("captured"):
            opened(store, sid, workspace, private=owner_kind == "captured-private")
        else:
            env["CLAUDNA_SESSION_STORE"] = "0"
            if owner_kind == "private-context":
                context = _session_cli("continuity", "context", "--session", sid, "--host", "claude",
                                       "--scope", f"workspace:{workspace}", "--privacy", "private", env=env)
                assert context.returncode == 0, context.stderr
        commands = [("handoff-write", "--session", sid, "--host", "claude", "--json")]
        # The reaper is procedural. This supplies its post-pruning v2 payload to the real writer,
        # followed by a checkpoint of those same session-owned bytes.
        if sid == later_sid:
            content = handoff(str(workspace), workflow_section=marker + "\n")
            commands.append((*commands[0], "--no-publish"))
        for command in commands:
            result = _session_cli(*command, data=content.encode(), env=env)
            assert result.returncode == 0, result.stdout
            output = json.loads(result.stdout)
            assert output["legacy_copy"]["status"] == "skipped"
            assert marker in Path(output["handoff_path"]).read_text()
            assert legacy.read_bytes() == original
            assert b"unresolved-job-42" not in legacy.read_bytes()


@pytest.mark.parametrize("section", [
    "",
    "one\ntwo",
    "one\n\n## Workflow Evidence (session-owned)\ntwo",
    "a" * 4097,
])
def test_handoff_rejects_unbounded_workflow_marker(section):
    content = handoff(workflow_section=f"{continuity.WORKFLOW_EVIDENCE_HEADING}\n{section}\n\n")
    with pytest.raises(ContinuityError, match="one marker section with one bounded record"):
        continuity._validate_handoff(content)


@pytest.mark.parametrize("example", [
    "```markdown\n## Workflow Evidence (session-owned)\nexample\n```",
    "  ~~~~text\n## Workflow Evidence (session-owned)\nexample\n~~~\nmore\n  ~~~~",
    "    ## Workflow Evidence (session-owned)\n    example",
    "<!--\n## Workflow Evidence (session-owned)\nexample\n-->",
])
def test_legacy_v2_copies_workflow_marker_examples(tmp_path, example):
    legacy = tmp_path / ".claude" / "session.md"
    legacy.parent.mkdir()
    legacy.write_text("old handoff\n")
    content = handoff(str(tmp_path)) + "\n## Activity\n\n" + example + "\n"
    assert continuity.write_legacy_copy(content, origin={"cwd": str(tmp_path)}, env={})["status"] == "written"
    assert legacy.read_text() == content


@pytest.mark.parametrize("case", ["valid", "drift", "other-owner", "other-scope", "public", "symlink", "extra-field"])
def test_private_referee_reader_packaged_command(store, tmp_path, monkeypatch, case):
    from claudna.referee_workflow import run_polish_round

    identity(monkeypatch, "owner")
    scope = "runtime:referee-test"
    artifacts = store.session("owner").paths.artifacts
    artifacts.mkdir(parents=True)
    original = artifacts / "original.md"
    original.write_bytes(b"synthetic accepted bytes")
    write_context(store, current_sid="owner", host="claude", scope=scope,
                  privacy="public" if case == "public" else "private")
    manifest = artifacts / "review-round.json"
    data = {
        "version": 1,
        "scope": canonical_scope(scope),
        "operation": "op-" + "e" * 32,
        "slice": "1" * 64,
        "round": 2,
        "snapshot": "2" * 64,
        "reports": [{"name": original.name, "sha256": hashlib.sha256(original.read_bytes()).hexdigest()}],
    }
    (store.root / "operations" / data["operation"]).mkdir(parents=True)
    if case == "extra-field":
        data["qualified"] = True
    manifest.write_text(json.dumps(data), encoding="utf-8")
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    if case == "drift":
        original.write_bytes(b"changed")
    if case == "symlink":
        target = artifacts / "real.md"
        original.rename(target)
        original.symlink_to(target)
    args = {
        "owner": "other" if case == "other-owner" else "owner",
        "host": "claude",
        "scope": "runtime:unrelated" if case == "other-scope" else scope,
        "manifest": manifest, "digest": digest,
    }
    cli = Path(__file__).resolve().parents[1] / "lib" / "claudna" / "session_store"
    command = [
        sys.executable, "-B", str(cli), "referee-round-read", "--root", str(store.root),
        "--session", args["owner"], "--host", args["host"], "--scope", args["scope"],
        "--manifest", str(manifest), "--sha256", digest,
    ]
    before = {file.relative_to(store.root): file.read_bytes() for file in store.root.rglob("*") if file.is_file()}
    result = subprocess.run(command, capture_output=True, text=True, cwd=tmp_path)
    assert result.returncode == (0 if case == "valid" else 2), result.stderr
    if case == "valid":
        assert json.loads(result.stdout) == {"status": "custody-verified", "report_count": 1}
    else:
        assert not result.stdout
    assert before == {file.relative_to(store.root): file.read_bytes() for file in store.root.rglob("*") if file.is_file()}

    composed = run_polish_round(store, **args, coordinator=None)
    assert composed.plan.action == "hold"
    assert composed.plan.reason == (
        "native coordinator unavailable" if case == "valid" else "missing or uncertain referee evidence, readback only"
    )
