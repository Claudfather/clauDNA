"""Session-owned handoffs and bounded pointer-only predecessor discovery."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import stat
import subprocess
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from .events import ARTIFACT_PROVIDERS
from .fsio import atomic_write_bytes, atomic_write_json, atomic_write_text, ensure_dir, exclusive_lock, read_json
from .paths import SCRATCH_LABEL_RE, validate_sid
from .project import latest_origin, load_lifecycle, session_facts
from .store import SessionHandle, SessionStore, owned_session

INDEX_LIMIT = 64 * 1024
REFERENCE_LIMIT = 256
HANDOFF_LIMIT = 1024 * 1024
CONTEXT_PATH = "artifacts/artifact-context.json"
# The handoff reference a fresh session's own workspace named as it opened (record_start).
START_PATH = "artifacts/continuity-start.json"
# The workflow a handoff publishes under (publish_handoff; skills/session/handoff.md, step 7).
HANDOFF_WORKFLOW = "session"
# The reason beside an answer that leaves an indexed reference out (resolve_predecessor). It names no session.
LEFT_OUT = "a reference was left out: its session is now marked private"
# Set to 0 to stop the compatibility copy at <cwd>/.claude/session.md (write_legacy_copy).
LEGACY_COPY_ENV = "CLAUDNA_HANDOFF_LEGACY_COPY"
_HOST_MARKER = re.compile(
    rb"^<!-- claudlobby first-adoption (canonical references|reference refresh) (begin|end) -->(?:\r?\n|\Z)", re.M)
# A line that opens or closes a block which something other than clauDNA keeps in a handoff file.
_BLOCK_MARKER = re.compile(rb"^<!-- ([^\r\n]+) (begin|end) -->[ \t]*(?:\r?\n|\Z)", re.M)
WORKFLOW_EVIDENCE_HEADING = "## Workflow Evidence (session-owned)"
WORKFLOW_EVIDENCE_LIMIT = 4096
_SHA256_RE = re.compile(r"[0-9a-f]{64}", re.ASCII)
_HANDOFF_TIME_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z", re.ASCII)
_CONTEXT_PROVIDERS = frozenset(ARTIFACT_PROVIDERS)


class ContinuityError(ValueError):
    """Continuity metadata is invalid, stale, conflicting, or outside its owner."""


@dataclass(frozen=True)
class ContinuitySelection:
    status: str
    source_sid: str | None = None
    handoff_path: Path | None = None
    artifact_path: Path | None = None
    reference_hash: str | None = None
    candidate_sids: tuple[str, ...] = ()
    reason: str | None = None


def _canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _has_control(value: str) -> bool:
    return any(unicodedata.category(char) == "Cc" for char in value)


def canonical_scope(scope: str) -> dict:
    """Canonicalize an explicit workspace path or stable runtime key."""
    if not isinstance(scope, str) or ":" not in scope:
        raise ContinuityError("scope must be workspace:<absolute-path> or runtime:<stable-key>")
    kind, value = scope.split(":", 1)
    if kind == "workspace":
        path = Path(value)
        if not path.is_absolute():
            raise ContinuityError("workspace scope must be absolute")
        try:
            canonical = path.resolve(strict=True)
        except OSError as exc:
            raise ContinuityError("workspace scope is unavailable") from exc
        if not canonical.is_dir():
            raise ContinuityError("workspace scope must resolve to a directory")
        value = str(canonical)
    elif kind == "runtime":
        if not value or len(value.encode("utf-8")) > 256 or _has_control(value):
            raise ContinuityError("runtime scope must be a nonempty stable key of at most 256 bytes")
    else:
        raise ContinuityError("scope kind must be workspace or runtime")
    return {"kind": kind, "value": value}


def _validate_scope(scope: object) -> dict:
    if not isinstance(scope, dict) or set(scope) != {"kind", "value"}:
        raise ContinuityError("scope must be a canonical tagged object")
    kind, value = scope.get("kind"), scope.get("value")
    if kind == "workspace" and isinstance(value, str):
        canonical = canonical_scope(f"workspace:{value}")
        if canonical != scope:
            raise ContinuityError("workspace scope is not canonical")
        return canonical
    if kind == "runtime" and isinstance(value, str):
        canonical = canonical_scope(f"runtime:{value}")
        if canonical != scope:
            raise ContinuityError("runtime scope is not canonical")
        return canonical
    raise ContinuityError("scope kind or value is invalid")


def scope_hash(scope: dict) -> str:
    """Hash the canonical tagged scope; workspace and runtime keys never collide by type."""
    return hashlib.sha256(_canonical_json(_validate_scope(scope))).hexdigest()


def reference_hash(reference: dict) -> str:
    """Hash the canonical JSON representation of one pointer reference."""
    if not isinstance(reference, dict):
        raise ContinuityError("reference must be an object")
    return hashlib.sha256(_canonical_json(reference)).hexdigest()


def _workflow(value: object) -> str:
    if not isinstance(value, str) or not SCRATCH_LABEL_RE.fullmatch(value):
        raise ContinuityError("workflow selector must use the ASCII label grammar")
    return value


def _index_location(store: SessionStore, scope: dict, *, create: bool = False) -> tuple[Path, Path]:
    digest = scope_hash(scope)
    root = store.root / "continuity"
    directory = root / digest
    if root.is_symlink() or directory.is_symlink():
        raise ContinuityError("continuity index directory is a symlink")
    if create:
        ensure_dir(directory)
    return directory / "index.json", directory / ".lock"


def _valid_relative_path(kind: str, relative: object) -> str:
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise ContinuityError("continuity path must be a relative POSIX path")
    path = Path(relative)
    if path.is_absolute() or any(part in ("", ".", "..") for part in relative.split("/")):
        raise ContinuityError("continuity path escapes its session")
    if kind == "handoff" and relative != "handoff.md":
        raise ContinuityError("handoff references must name handoff.md")
    if kind == "artifact" and (not relative.startswith("artifacts/") or relative == CONTEXT_PATH):
        raise ContinuityError("artifact references must name an artifact file")
    return relative


def _valid_index(index: object, scope: dict) -> dict:
    if not isinstance(index, dict) or set(index) != {"version", "scope_hash", "scope", "refs", "legacy_import_refs"}:
        raise ContinuityError("continuity index has an unknown schema")
    digest = scope_hash(scope)
    if (type(index["version"]) is not int or index["version"] != 1
            or index["scope_hash"] != digest or index["scope"] != scope
            or not isinstance(index["refs"], list) or not isinstance(index["legacy_import_refs"], list)):
        raise ContinuityError("continuity index does not match its canonical scope")
    if len(index["refs"]) + len(index["legacy_import_refs"]) > REFERENCE_LIMIT:
        raise ContinuityError("continuity index exceeds 256 references")
    identities = set()
    for ref in index["refs"]:
        if not isinstance(ref, dict) or set(ref) != {"kind", "native_sid", "relative_path", "workflow_selector"}:
            raise ContinuityError("continuity reference has an unknown schema")
        if ref["kind"] not in ("handoff", "artifact"):
            raise ContinuityError("continuity reference kind is invalid")
        try:
            validate_sid(ref["native_sid"])
        except (TypeError, ValueError) as exc:
            raise ContinuityError("continuity reference session ID is invalid") from exc
        _valid_relative_path(ref["kind"], ref["relative_path"])
        _workflow(ref["workflow_selector"])
        identity = (ref["kind"], ref["workflow_selector"])
        if identity in identities:
            raise ContinuityError("continuity index contains duplicate reference identities")
        identities.add(identity)
    import_keys = set()
    for ref in index["legacy_import_refs"]:
        if not isinstance(ref, dict) or set(ref) != {"source_key_hash", "receipt_native_sid", "receipt_relative_path"}:
            raise ContinuityError("legacy import reference has an unknown schema")
        if not isinstance(ref["source_key_hash"], str) or not _SHA256_RE.fullmatch(ref["source_key_hash"]):
            raise ContinuityError("legacy import source key is invalid")
        if ref["source_key_hash"] in import_keys:
            raise ContinuityError("continuity index contains duplicate import references")
        import_keys.add(ref["source_key_hash"])
        try:
            validate_sid(ref["receipt_native_sid"])
        except (TypeError, ValueError) as exc:
            raise ContinuityError("legacy receipt session ID is invalid") from exc
        relative = ref["receipt_relative_path"]
        if (not isinstance(relative, str) or not relative.startswith("artifacts/imports/")
                or "\\" in relative or any(part in ("", ".", "..") for part in relative.split("/"))):
            raise ContinuityError("legacy receipt path is invalid")
    if len(_index_bytes(index)) > INDEX_LIMIT:
        raise ContinuityError("continuity index exceeds 64 KiB")
    return index


def _empty_index(scope: dict) -> dict:
    return {"version": 1, "scope_hash": scope_hash(scope), "scope": scope,
            "refs": [], "legacy_import_refs": []}


def _index_bytes(index: dict) -> bytes:
    return (json.dumps(index, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def _read_index(store: SessionStore, scope: dict) -> dict:
    path, _ = _index_location(store, scope)
    if path.is_symlink():
        raise ContinuityError("continuity index is a symlink")
    try:
        with path.open("rb") as stream:
            raw = stream.read(INDEX_LIMIT + 1)
    except FileNotFoundError:
        return _empty_index(scope)
    except OSError as exc:
        raise ContinuityError("continuity index is unreadable") from exc
    if len(raw) > INDEX_LIMIT:
        raise ContinuityError("continuity index exceeds 64 KiB")
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise ContinuityError("continuity index is malformed") from exc
    if value is None:
        raise ContinuityError("continuity index is malformed")
    return _valid_index(value, scope)


def _index_transaction(store: SessionStore, scope: dict, mutate: Callable[[dict], object]) -> tuple[dict, object]:
    path, lock_path = _index_location(store, scope, create=True)
    if lock_path.is_symlink():
        raise ContinuityError("continuity lock is a symlink")
    with exclusive_lock(lock_path) as taken:
        if not taken:
            raise ContinuityError("continuity index is busy")
        index = _read_index(store, scope)
        before = _index_bytes(index)
        result = mutate(index)
        _valid_index(index, scope)
        data = _index_bytes(index)
        if data != before:
            atomic_write_text(path, data.decode("utf-8"), durable=True)
        return index, result


def _session_path(handle: SessionHandle, relative: str, *, must_exist: bool) -> Path:
    path = handle.paths.dir / relative
    session_root = _validate_session_location(handle)
    resolved = path.resolve(strict=must_exist)
    try:
        resolved.relative_to(session_root)
    except ValueError as exc:
        raise ContinuityError("continuity path resolves outside its owning session") from exc
    if must_exist and (not resolved.is_file()):
        raise ContinuityError("continuity payload is not a regular file")
    return path


def _validate_session_location(handle: SessionHandle) -> Path:
    """Allow the configured store root to resolve, but never follow a sessions/SID escape."""
    effective_root = handle.paths.root.resolve(strict=False)
    sessions_root = effective_root / "sessions"
    if (handle.paths.root / "sessions").resolve(strict=False) != sessions_root:
        raise ContinuityError("sessions directory resolves outside the configured store")
    session_root = handle.paths.dir.resolve(strict=False)
    if session_root != sessions_root / handle.sid:
        raise ContinuityError("session directory resolves outside its native owner path")
    return session_root


def _read_context(handle: SessionHandle) -> dict | None:
    path = handle.paths.dir / CONTEXT_PATH
    if path.is_symlink():
        raise ContinuityError("artifact context is a symlink")
    try:
        if path.stat().st_size > INDEX_LIMIT:
            raise ContinuityError("artifact context exceeds 64 KiB")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ContinuityError("artifact context is unreadable") from exc
    resolved = _session_path(handle, CONTEXT_PATH, must_exist=True)
    value = read_json(resolved)
    if not isinstance(value, dict) or set(value) != {"version", "native_sid", "provider", "scopes", "privacy"}:
        raise ContinuityError("artifact context has an unknown schema")
    if (type(value["version"]) is not int or value["version"] != 1 or value["native_sid"] != handle.sid
            or not isinstance(value["provider"], str) or value["provider"] not in _CONTEXT_PROVIDERS
            or value["privacy"] not in ("public", "private")
            or not isinstance(value["scopes"], list) or len(value["scopes"]) > REFERENCE_LIMIT):
        raise ContinuityError("artifact context is malformed")
    seen = set()
    for raw_scope in value["scopes"]:
        canonical = _validate_scope(raw_scope)
        key = _canonical_json(canonical)
        if key in seen:
            raise ContinuityError("artifact context contains duplicate scopes")
        seen.add(key)
    return value


def _lifecycle(handle: SessionHandle) -> tuple[str, object | None, object | None]:
    state = handle.capture_state()
    if state != "captured":
        return state, None, None
    lifecycle = load_lifecycle(handle.paths)
    if lifecycle.projected_from["skipped"]:
        return "corrupt", None, None
    facts = session_facts(lifecycle.events)
    if facts.agent_cli == "grok-build" and not facts.private:
        # Delegate records job ownership only. Its launch cwd grants no artifact
        # access. Keep the same explicit sharing context as before the first job.
        context = _read_context(handle)
        if context and context["provider"] != facts.agent_cli:
            return "corrupt", None, None
        return "artifact-only", None, None
    return state, facts, latest_origin(lifecycle.events)


def _scope_in_context(context: dict | None, scope: dict) -> bool:
    return bool(context and scope in context["scopes"])


def _write_context_locked(handle: SessionHandle, host: str, scope: dict, privacy: str) -> Path:
    path = handle.paths.dir / CONTEXT_PATH
    if path.is_symlink():
        raise ContinuityError("artifact context is a symlink")
    context = _read_context(handle) or {"version": 1, "native_sid": handle.sid, "provider": host,
                                        "scopes": [], "privacy": privacy}
    if context["provider"] != host:
        raise ContinuityError("artifact context owner provider changed")
    scopes = list(context["scopes"])
    if scope not in scopes:
        scopes.append(scope)
    context = {"version": 1, "native_sid": handle.sid, "provider": host, "scopes": scopes,
               "privacy": privacy}
    if len(scopes) > REFERENCE_LIMIT or len(json.dumps(context, ensure_ascii=False).encode("utf-8")) > INDEX_LIMIT:
        raise ContinuityError("artifact context exceeds its bound")
    ensure_dir(path.parent)
    _session_path(handle, CONTEXT_PATH, must_exist=False)
    atomic_write_json(path, context, durable=True)
    return path


def _origin_binds(origin: dict | None, scope: dict) -> bool:
    if scope["kind"] != "workspace" or not isinstance(origin, dict):
        return False
    cwd = origin.get("cwd")
    if not isinstance(cwd, str) or not Path(cwd).is_absolute():
        return False
    try:
        return canonical_scope(f"workspace:{cwd}") == scope
    except ContinuityError:
        return False


def _session_scope_privacy(handle: SessionHandle, scope: dict) -> str:
    state, facts, origin = _lifecycle(handle)
    if state == "captured":
        if facts.private:
            return "private"
        if _origin_binds(origin, scope):
            try:
                context = _read_context(handle)
            except ContinuityError:
                return "unavailable"
            if context and context["provider"] != facts.agent_cli:
                return "unavailable"
            return "public"
        try:
            context = _read_context(handle)
        except ContinuityError:
            return "unavailable"
        if context and context["provider"] != facts.agent_cli:
            return "unavailable"
        if _scope_in_context(context, scope):
            return "public"
        return "unbound"
    if state == "artifact-only":
        context = _read_context(handle)
        if not context or context["native_sid"] != handle.sid or not _scope_in_context(context, scope):
            return "unavailable"
        return context["privacy"]
    return "unavailable"


def _reference_path(store: SessionStore, ref: dict) -> Path:
    handle = store.session(ref["native_sid"])
    return _session_path(handle, ref["relative_path"], must_exist=True)


def _private_owners(store: SessionStore, index: dict) -> set[str]:
    """The sessions now marked private among the owners of the index's entries.

    A session can publish or import first and be marked private later, and its
    entries stay. The mark is read from the owner's own log, so an owner that is
    missing or cannot be read is never among them, and its entry still stops
    whoever needs it.
    """
    owners = {ref["native_sid"] for ref in index["refs"]}
    owners |= {ref["receipt_native_sid"] for ref in index["legacy_import_refs"]}
    private = set()
    for sid in owners:
        owner = store.session(sid)
        try:
            _validate_session_location(owner)
            state, facts, _ = _lifecycle(owner)
        except (OSError, ValueError, RuntimeError):  # RuntimeError: a symlink loop, before Python 3.13
            continue
        if state == "captured" and facts.private:
            private.add(sid)
    return private


def _drop_private(store: SessionStore, index: dict) -> bool:
    """Drop what sessions now marked private left in the index. True if that took all its handoff references."""
    private = _private_owners(store, index)
    handoffs = [ref["native_sid"] in private for ref in index["refs"] if ref["kind"] == "handoff"]
    index["refs"] = [ref for ref in index["refs"] if ref["native_sid"] not in private]
    index["legacy_import_refs"] = [ref for ref in index["legacy_import_refs"]
                                   if ref["receipt_native_sid"] not in private]
    return bool(handoffs) and all(handoffs)


def _is_public(store: SessionStore, sid: str, scope: dict) -> bool:
    """Whether an answer about ``scope`` may name this session to another one."""
    owner = store.session(sid)
    try:
        _validate_session_location(owner)
        return _session_scope_privacy(owner, scope) == "public"
    except (OSError, ValueError, RuntimeError):
        return False


def _selection(status: str, *, ref: dict | None = None, path: Path | None = None,
               candidates: tuple[str, ...] = (), reason: str | None = None) -> ContinuitySelection:
    return ContinuitySelection(
        status=status,
        source_sid=ref["native_sid"] if ref else None,
        handoff_path=path if ref and ref["kind"] == "handoff" else None,
        artifact_path=path if ref and ref["kind"] == "artifact" else None,
        reference_hash=reference_hash(ref) if ref else None,
        candidate_sids=candidates,
        reason=reason,
    )


def resolve_predecessor(store: SessionStore, *, current_sid: str, host: str, scope: str | dict,
                        kind: str = "handoff", workflow: str | None = None,
                        from_session: str | None = None) -> ContinuitySelection:
    """Resolve one explicit scoped pointer without scanning session history.

    What a session left in the index before it was marked private is skipped. The
    reason beside ``none`` or ``found`` then says that a reference was left out,
    and never names its session. An explicit source that is now private stays
    ``unavailable``.
    """
    if kind not in ("handoff", "artifact"):
        raise ContinuityError("kind must be handoff or artifact")
    if workflow is not None:
        workflow = _workflow(workflow)
    try:
        current, _, _, _ = _owner_locked(store, current_sid, host)
    except (OSError, ValueError, ContinuityError) as exc:
        return _selection("unavailable", reason=str(exc))
    canonical = _validate_scope(scope) if isinstance(scope, dict) else canonical_scope(scope)
    if kind == "handoff" and from_session == current_sid:
        try:
            path = _session_path(current, "handoff.md", must_exist=True)
        except FileNotFoundError:
            return _selection("none")
        except (OSError, ValueError, ContinuityError) as exc:
            return _selection("unavailable", reason=str(exc))
        return ContinuitySelection("found", source_sid=current_sid, handoff_path=path,
                                   candidate_sids=(current_sid,))
    try:
        index = _read_index(store, canonical)
        private = _private_owners(store, index)
        for receipt_ref in index["legacy_import_refs"]:
            if receipt_ref["receipt_native_sid"] not in private:
                _indexed_receipt(store, canonical, receipt_ref)
    except (OSError, ValueError) as exc:
        return _selection("unavailable", reason=str(exc))
    refs = [ref for ref in index["refs"] if ref["kind"] == kind
            and (workflow is None or ref["workflow_selector"] == workflow)]
    left_out = None
    if from_session is not None:
        try:
            validate_sid(from_session)
        except ValueError as exc:
            raise ContinuityError("from-session ID is invalid") from exc
        refs = [ref for ref in refs if ref["native_sid"] == from_session]
        if not refs:
            if kind == "handoff":
                source = store.session(from_session)
                try:
                    _validate_session_location(source)
                    if _session_scope_privacy(source, canonical) == "public":
                        path = _session_path(source, "handoff.md", must_exist=True)
                        return ContinuitySelection("found", source_sid=from_session, handoff_path=path,
                                                   candidate_sids=(from_session,))
                except FileNotFoundError:
                    return _selection("unavailable", reason="explicit source handoff is missing")
                except (OSError, ValueError, ContinuityError):
                    return _selection("unavailable", reason="explicit source is private, stale, or unverifiable")
            return _selection("unavailable", reason="explicit source has no matching published reference")
    elif any(ref["native_sid"] in private for ref in refs):
        refs = [ref for ref in refs if ref["native_sid"] not in private]
        left_out = LEFT_OUT
    if not refs:
        return _selection("none", reason=left_out)

    valid: list[tuple[dict, Path]] = []
    had_unavailable = False
    private_explicit = False
    for ref in refs:
        source = store.session(ref["native_sid"])
        try:
            _validate_session_location(source)
            privacy = _session_scope_privacy(source, canonical)
        except (OSError, ValueError, ContinuityError):
            had_unavailable = True
            continue
        if privacy == "private":
            had_unavailable = True
            private_explicit |= from_session == ref["native_sid"]
            continue
        if privacy != "public":
            had_unavailable = True
            continue
        try:
            path = _reference_path(store, ref)
        except (OSError, ValueError, ContinuityError):
            had_unavailable = True
            continue
        valid.append((ref, path))
    if private_explicit:
        return _selection("unavailable", reason="explicit source is private or unverifiable")
    if had_unavailable:
        return _selection("unavailable", candidates=tuple(dict.fromkeys(ref["native_sid"] for ref, _ in valid)),
                           reason="one or more published references are stale or unavailable")
    if not from_session:
        valid = [(ref, path) for ref, path in valid if ref["native_sid"] != current_sid]
    if not valid:
        return _selection("none", reason=left_out)
    candidates = tuple(dict.fromkeys(ref["native_sid"] for ref, _ in valid))
    if len(valid) > 1:
        return _selection("ambiguous", candidates=candidates, reason="select a workflow or source session")
    ref, path = valid[0]
    return _selection("found", ref=ref, path=path, candidates=candidates, reason=left_out)


def _owner_locked(store: SessionStore, sid: str, host: str) -> tuple[SessionHandle, str, object | None, object | None]:
    handle = store.session(sid)
    _validate_session_location(handle)
    handle = owned_session(store, sid, host)
    state, facts, origin = _lifecycle(handle)
    if state not in ("absent", "captured", "artifact-only"):
        raise ContinuityError("session lifecycle is partial, corrupt, or unavailable")
    if state == "captured" and facts.agent_cli != host:
        raise ContinuityError("provider does not match recorded session owner")
    if state == "artifact-only":
        context = _read_context(handle)
        if context and context["provider"] != host:
            raise ContinuityError("artifact context provider does not match native owner")
    return handle, state, facts, origin


def selected_artifact(store: SessionStore, *, current_sid: str, host: str, scope: str,
                      from_session: str, path: Path, private_owner_only: bool = False) -> ContinuitySelection:
    """Validate an explicitly selected artifact, without publishing or scanning pointers."""
    try:
        _owner_locked(store, current_sid, host)
        canonical = canonical_scope(scope)
        source = store.session(from_session)
        session_root = _validate_session_location(source)
        if private_owner_only:
            context = _read_context(source)
            if (from_session != current_sid or not _scope_in_context(context, canonical)
                    or _session_scope_privacy(source, canonical) != "private"):
                raise ContinuityError("private artifact scope or owner unavailable")
        if from_session != current_sid and _session_scope_privacy(source, canonical) != "public":
            raise ContinuityError("selected artifact owner is private, unbound, or unverifiable")
        if not path.is_absolute():
            raise ContinuityError("selected artifact path must be absolute")
        relative = path.resolve(strict=True).relative_to(session_root).as_posix()
        _valid_relative_path("artifact", relative)
        selected = _session_path(source, relative, must_exist=True)
        return ContinuitySelection("found", source_sid=from_session, artifact_path=selected,
                                   candidate_sids=(from_session,))
    except (OSError, ValueError, RuntimeError) as exc:
        return _selection("unavailable", reason=str(exc))


def write_context(store: SessionStore, *, current_sid: str, host: str, scope: str | dict,
                  privacy: str) -> Path:
    """Record explicit owner scope/privacy metadata without creating lifecycle events."""
    if privacy not in ("public", "private"):
        raise ContinuityError("privacy must be public or private")
    canonical = _validate_scope(scope) if isinstance(scope, dict) else canonical_scope(scope)
    handle = store.session(current_sid)
    _validate_session_location(handle)
    owned_session(store, current_sid, host)
    with handle._locked():
        handle, state, facts, _ = _owner_locked(store, current_sid, host)
        expected_privacy = "private" if state == "captured" and facts.private else "public"
        if state == "captured" and privacy != expected_privacy:
            raise ContinuityError("captured lifecycle privacy is authoritative")
        path = _write_context_locked(handle, host, canonical, expected_privacy if state == "captured" else privacy)
    return path


def _workflow_evidence_present(body: str) -> bool:
    """Read the single optional leading section without scanning ordinary Markdown."""
    lines = (line.rstrip() for line in body.splitlines() if line.strip())
    if next(lines, "") != WORKFLOW_EVIDENCE_HEADING:
        return False
    record = next(lines, "")
    following = next(lines, "")
    if (not record or record.startswith("## ") or len(record.encode("utf-8")) > WORKFLOW_EVIDENCE_LIMIT
            or (following and (not following.startswith("## ") or following == WORKFLOW_EVIDENCE_HEADING))):
        raise ContinuityError("handoff workflow evidence must be one marker section with one bounded record")
    return True


def _validate_handoff(content: str) -> tuple[dict[str, str], bool]:
    if not isinstance(content, str) or len(content.encode("utf-8")) > HANDOFF_LIMIT or "\x00" in content:
        raise ContinuityError("handoff must be text no larger than 1 MiB")
    if not content.startswith("---\n"):
        raise ContinuityError("handoff must have a v2 YAML frontmatter header")
    end = content.find("\n---\n", 4)
    if end < 0:
        raise ContinuityError("handoff frontmatter is incomplete")
    fields = {}
    for line in content[4:end].splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        if key in fields:
            raise ContinuityError(f"handoff frontmatter repeats {key}")
        fields[key] = value.strip().strip("\"'")
    if fields.get("schema_version") != "2" or not Path(fields.get("cwd", "")).is_absolute():
        raise ContinuityError("handoff must declare schema_version 2 and an absolute cwd")
    timestamp = fields.get("last_updated", "")
    if not _HANDOFF_TIME_RE.fullmatch(timestamp):
        raise ContinuityError("handoff last_updated must be an ISO-8601 UTC timestamp")
    try:
        # Python 3.9 accepts only three or six fractional digits, while newer
        # versions accept arbitrary precision and truncate to microseconds.
        # Normalize to six digits before parsing on the supported floor.
        base, separator, fraction = timestamp[:-1].partition(".")
        if separator:
            timestamp = f"{base}.{fraction[:6].ljust(6, '0')}Z"
        parsed = datetime.fromisoformat(timestamp[:-1] + "+00:00")
    except ValueError as exc:
        raise ContinuityError("handoff last_updated is not a valid timestamp") from exc
    if parsed.utcoffset() is None or parsed.utcoffset().total_seconds() != 0:
        raise ContinuityError("handoff last_updated must be UTC")
    return fields, _workflow_evidence_present(content[end + 5:])


def write_handoff(store: SessionStore, *, current_sid: str, host: str, content: str) -> Path:
    """Durably replace only the current native session's v2 handoff."""
    target, _ = write_handoff_with_origin(store, current_sid=current_sid, host=host, content=content)
    return target


def write_handoff_with_origin(store: SessionStore, *, current_sid: str, host: str,
                              content: str) -> tuple[Path, dict | None]:
    """Return the latest recorded origin from the same locked owner check as the write."""
    _validate_handoff(content)
    handle = store.session(current_sid)
    _validate_session_location(handle)
    owned_session(store, current_sid, host)
    with handle._locked():
        handle, _, _, origin = _owner_locked(store, current_sid, host)
        target = handle.paths.handoff
        _session_path(handle, "handoff.md", must_exist=False)
        _replace_handoff(target, content)
    return target, origin if isinstance(origin, dict) else None


def _foreign_blocks(data: bytes) -> list[tuple[bytes, int, int]]:
    """Name, start and end of each closed marker block, the outermost ones only. A marker without its pair is text."""
    blocks: list[tuple[bytes, int, int]] = []
    begun: list[tuple[bytes, int]] = []
    waiting: Counter[bytes] = Counter()
    for marker in _BLOCK_MARKER.finditer(data):
        name, edge = marker.groups()
        if edge == b"begin":
            begun.append((name, marker.start()))
            waiting[name] += 1
        elif waiting[name]:
            other = None
            while other != name:  # a marker inside this block that never closed is part of its text
                other, start = begun.pop()
                waiting[other] -= 1
            while blocks and blocks[-1][1] > start:
                blocks.pop()
            blocks.append((name, start, marker.end()))
    return blocks


def _keep_foreign_blocks(previous: bytes, sent: bytes) -> bytes:
    """``sent`` with each block of ``previous`` that clauDNA did not write, byte for byte.

    The kept blocks end the file in their old order, so one that was last stays
    last. A block sent under the same name gives way to the one in the file:
    only its owner changes it. It can hold any bytes, so nothing here decodes it.
    """
    kept = _foreign_blocks(previous)
    if not kept:
        return sent
    names = {name for name, _, _ in kept}
    parts, at = [], 0
    for name, start, end in _foreign_blocks(sent):
        if name in names:
            parts.append(sent[at:start])
            at = end
    body = b"".join([*parts, sent[at:]])
    if not body.endswith(b"\n"):
        body += b"\n"
    return body + b"".join(previous[start:end] for _, start, end in kept)


def _replace_handoff(target: Path, content: str) -> None:
    """Save the session's own handoff. What others keep in the file never refuses the save."""
    data = content.encode("utf-8")
    with contextlib.suppress(FileNotFoundError):
        data = _keep_foreign_blocks(target.read_bytes(), data)
    atomic_write_bytes(target, data, durable=True)


def _host_reference_tail(data: bytes) -> bytes:
    """Return the final opaque host block. Refuse ambiguous markers or a host-owned refresh envelope."""
    markers = list(_HOST_MARKER.finditer(data))
    if not markers:
        return b""
    if ([marker.groups() for marker in markers] != [(b"canonical references", b"begin"),
                                                   (b"canonical references", b"end")]
            or data[markers[-1].end():].strip()):
        raise ContinuityError("cannot refresh a legacy handoff with misplaced markers or a host-owned envelope")
    return data[markers[0].start():]


def _repository_boundary(directory: Path) -> bool:
    """Recognize checkouts and Git directories without running Git at the destination."""
    def present(name: str) -> bool:
        try:
            (directory / name).lstat()
        except FileNotFoundError:
            return False
        return True

    # Bare repositories have no .git child. Linked Git directories can keep
    # their objects and refs in a separate common directory.
    return present(".git") or (
        present("HEAD") and (present("commondir") or (present("objects") and present("refs")))
    )


def _legacy_workspace(cwd: str, origin: dict | None) -> Path | None:
    """Allow the recorded cwd or another directory in that exact Git worktree."""
    if not origin or not isinstance(origin.get("cwd"), str):
        return None
    recorded = Path(origin["cwd"])
    try:
        # A symlink substituted for the recorded path must not rebind the session.
        if not recorded.is_absolute() or recorded.resolve(strict=True) != recorded or not recorded.is_dir():
            return None
        requested = Path(cwd).resolve(strict=True)
        if requested == recorded:
            return recorded
        if not origin.get("repo") or not requested.is_dir():
            return None

        # session.opened records only the top-level basename. Discover the root
        # from the owner, never by running Git in a directory named by the text.
        result = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "rev-parse", "--show-toplevel"],
            cwd=recorded, env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            capture_output=True, check=True, timeout=1,
        )
        root = Path(os.fsdecode(result.stdout.removesuffix(b"\n")))
        if root.name != origin["repo"] or not recorded.is_relative_to(root) or not requested.is_relative_to(root):
            return None
        # A nested checkout, submodule or linked worktree is a separate project.
        current = requested
        while current != root:
            if _repository_boundary(current):
                return None
            current = current.parent
        return requested
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return None


def write_legacy_copy(content: str, *, origin: dict | None, env=None) -> dict:
    """Refresh an existing ``<cwd>/.claude/session.md`` with a written v2 handoff, for a compatibility window.

    Readers outside clauDNA still read the per-cwd file that 0.34.x wrote
    (Claudfather/Claudlobby#2924). The same handoff, and so the same
    ``last_updated``, replaces that file atomically and keeps the blocks that
    others wrote there. It does so only when the file already exists as a
    regular file in a real ``<cwd>/.claude`` directory: this never creates the
    file or the directory and never follows a symlink at either. A
    repository can track ``.claude/`` without ignoring ``session.md``, and no
    writer manages ``.gitignore``, so a created file could be committed. A
    private session's handoff is copied too: the private mark stops summaries
    and harvest, not the handoff. A session-owned workflow evidence marker
    suppresses the entire copy.
    ``CLAUDNA_HANDOFF_LEGACY_COPY=0`` turns the copy off. The outcome is returned
    and never fails the session-owned write it follows. A later release removes
    the copy, with notice.
    """
    env = os.environ if env is None else env
    if env.get(LEGACY_COPY_ENV) == "0":
        return {"status": "off", "path": None, "reason": f"{LEGACY_COPY_ENV}=0"}
    fields, has_workflow_evidence = _validate_handoff(content)
    if has_workflow_evidence:
        reason = "session-owned workflow evidence suppresses the legacy copy"
        return {"status": "skipped", "path": None, "reason": reason}
    workspace = _legacy_workspace(fields["cwd"], origin)
    if workspace is None:
        return {"status": "skipped", "path": None, "reason": "the handoff cwd is not the session's origin"}
    directory = workspace / ".claude"
    target = directory / "session.md"
    try:
        info = directory.lstat()
    except FileNotFoundError:
        return {"status": "skipped", "path": str(target), "reason": "the handoff cwd has no .claude directory"}
    except OSError as exc:
        return {"status": "failed", "path": str(target), "reason": str(exc)}
    if not stat.S_ISDIR(info.st_mode):
        reason = ".claude is not a directory; a symlink is never followed"
        return {"status": "skipped", "path": str(target), "reason": reason}
    try:
        # Check only after excluding a symlink, even for the exact recorded cwd.
        if _repository_boundary(directory):
            return {"status": "skipped", "path": None, "reason": ".claude belongs to a separate repository"}
        info = target.lstat()
    except FileNotFoundError:
        reason = "there is no session.md to refresh; the copy never creates one"
        return {"status": "skipped", "path": str(target), "reason": reason}
    except OSError as exc:
        return {"status": "failed", "path": str(target), "reason": str(exc)}
    if not stat.S_ISREG(info.st_mode):
        reason = "session.md is not a regular file; a symlink is never followed"
        return {"status": "skipped", "path": str(target), "reason": reason}
    try:
        fd = os.open(target, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise ContinuityError("legacy handoff changed before inspection")
            previous = stream.read(HANDOFF_LIMIT + 1)
        if len(previous) > HANDOFF_LIMIT:
            raise ContinuityError("legacy handoff exceeds the inspection limit")
        references = _host_reference_tail(previous)
        data = _keep_foreign_blocks(previous, content.encode("utf-8"))
        if len(data) > HANDOFF_LIMIT:
            raise ContinuityError("legacy handoff would exceed the inspection limit")
        if _host_reference_tail(data) != references:
            raise ContinuityError("legacy copy would change host-owned canonical references")
        atomic_write_bytes(target, data, durable=True)
    except (ValueError, OSError) as exc:
        return {"status": "failed", "path": str(target), "reason": str(exc)}
    return {"status": "written", "path": str(target), "reason": None}


def publish_reference(store: SessionStore, *, current_sid: str, host: str, scope: str | dict,
                      kind: str, workflow: str, relative_path: str,
                      expect: str | None = None) -> ContinuitySelection:
    """Publish a bounded pointer with exact-reference compare-and-swap semantics."""
    if kind not in ("handoff", "artifact"):
        raise ContinuityError("kind must be handoff or artifact")
    workflow = _workflow(workflow)
    relative_path = _valid_relative_path(kind, relative_path)
    if expect is not None and (not isinstance(expect, str) or not _SHA256_RE.fullmatch(expect)):
        raise ContinuityError("expect must be a canonical reference SHA-256")
    canonical = _validate_scope(scope) if isinstance(scope, dict) else canonical_scope(scope)
    handle = store.session(current_sid)
    _validate_session_location(handle)
    owned_session(store, current_sid, host)
    with handle._locked():
        handle, state, facts, origin = _owner_locked(store, current_sid, host)
        context = _read_context(handle)
        privacy = ("private" if facts.private else "public") if state == "captured" else (
            context["privacy"] if context else "unavailable")
        if privacy != "public":
            raise ContinuityError("private session references are never globally indexed")
        origin_bound = state == "captured" and _origin_binds(origin, canonical)
        if state == "captured" and not origin_bound and not _scope_in_context(context, canonical):
            # Publication is an explicit owner action; retain that scope binding
            # so later discovery does not infer it from cwd or timestamps.
            _write_context_locked(handle, host, canonical, "public")
        elif state == "artifact-only" and (not _scope_in_context(context, canonical)
                                             or context["privacy"] != "public"):
            raise ContinuityError("capture-off publication requires explicit public artifact context")
        path = _session_path(handle, relative_path, must_exist=True)
        ref = {"kind": kind, "native_sid": current_sid, "relative_path": relative_path,
               "workflow_selector": workflow}

        def mutate(index):
            existing = next((item for item in index["refs"]
                             if (item["kind"], item["workflow_selector"]) == (kind, workflow)), None)
            if existing is None and expect is not None:
                raise ContinuityError("continuity reference changed; retry with a fresh reference")
            if existing is not None and (expect is None or reference_hash(existing) != expect):
                # A resolver leaves a private session's reference out, so its hash cannot be asked for.
                if expect is not None or existing["native_sid"] not in _private_owners(store, index):
                    raise ContinuityError("replacing a continuity reference requires its exact current hash")
            if existing is None:
                index["refs"].append(ref)
            else:
                index["refs"][index["refs"].index(existing)] = ref
            return ref

        _, published = _index_transaction(store, canonical, mutate)
    return _selection("found", ref=published, path=path, candidates=(current_sid,))


def _origin_scope(origin: object) -> dict | None:
    """The workspace scope a captured session's recorded cwd binds (as :func:`_origin_binds` tests), or None."""
    cwd = origin.get("cwd") if isinstance(origin, dict) else None
    if not isinstance(cwd, str) or not Path(cwd).is_absolute():
        return None
    try:
        return canonical_scope(f"workspace:{cwd}")
    except ContinuityError:
        return None


def _handoff_slot(index: dict) -> dict | None:
    """The scope's handoff reference under :data:`HANDOFF_WORKFLOW`: the one a handoff publishes."""
    return next((ref for ref in index["refs"]
                 if (ref["kind"], ref["workflow_selector"]) == ("handoff", HANDOFF_WORKFLOW)), None)


def record_start(store: SessionStore, handle: SessionHandle) -> Path | None:
    """Record which handoff reference a fresh captured session's own workspace names as it opens.

    The store's opening SessionStart calls this for a new session (startup,
    clear, fork) once the opening is recorded. :func:`publish_handoff` later
    replaces only the reference recorded here: the reference hash, or null when
    the slot was empty. The index is read, never created or written, and a
    record already there is kept, so it stays the pointer as the session first
    opened. Returns the record's path, or None when nothing was recorded.
    """
    state, _, origin = _lifecycle(handle)
    scope = _origin_scope(origin) if state == "captured" else None
    if scope is None:
        return None
    path = handle.paths.dir / START_PATH
    with handle._locked():
        if path.exists() or path.is_symlink():
            return None
        slot = _handoff_slot(_read_index(store, scope))
        record = {"version": 1, "native_sid": handle.sid, "scope": scope, "workflow_selector": HANDOFF_WORKFLOW,
                  "reference_hash": reference_hash(slot) if slot else None}
        ensure_dir(path.parent)
        _session_path(handle, START_PATH, must_exist=False)
        atomic_write_json(path, record)
    return path


def _read_start(handle: SessionHandle, scope: dict) -> tuple[bool, str | None]:
    """``(recorded, reference_hash)`` from the session's start record for ``scope``; a bad record is no record."""
    path = handle.paths.dir / START_PATH
    try:
        if path.is_symlink() or path.stat().st_size > INDEX_LIMIT:
            return False, None
        value = read_json(_session_path(handle, START_PATH, must_exist=True))
    except (OSError, ContinuityError):
        return False, None
    if (not isinstance(value, dict)
            or set(value) != {"version", "native_sid", "scope", "workflow_selector", "reference_hash"}
            or type(value["version"]) is not int or value["version"] != 1 or value["native_sid"] != handle.sid
            or value["scope"] != scope or value["workflow_selector"] != HANDOFF_WORKFLOW):
        return False, None
    recorded = value["reference_hash"]
    if recorded is not None and not (isinstance(recorded, str) and _SHA256_RE.fullmatch(recorded)):
        return False, None
    return True, recorded


def _handoff_outcome(status: str, *, scope: dict | None = None, source_sid: str | None = None,
                     ref_hash: str | None = None, reason: str | None = None) -> dict:
    return {"status": status, "scope": f"{scope['kind']}:{scope['value']}" if scope else None,
            "source_sid": source_sid, "reference_hash": ref_hash, "reason": reason}


def unpublished(reason: str) -> dict:
    """The outcome of a write that leaves the scope's pointer where it is by request (a checkpoint)."""
    return _handoff_outcome("kept", reason=reason)


def publish_handoff(store: SessionStore, *, current_sid: str, host: str) -> dict:
    """Point the session's own workspace at the ``handoff.md`` it just wrote, when the session may publish.

    ``handoff-write`` calls this after a verified write, so the pointer no longer
    waits for a second command the model can skip (#496). A non-private captured
    session publishes for the workspace its recorded cwd binds, under
    :data:`HANDOFF_WORKFLOW`; private and capture-off sessions stay local
    (``local``). The swap is :func:`publish_reference`'s compare-and-swap, with
    the expected reference read from the session's start record
    (:func:`record_start`): it replaces that reference, fills an empty slot, or
    keeps the session's own. What sessions now marked private left in the index
    is dropped first. A reference another session published after this one
    opened, or any other session's when there is no record, is left in place and
    returned as ``conflict``, with that session's ID only while it is public.
    Never raises: the outcome goes beside the write, which it never undoes.
    """
    try:
        return _publish_handoff(store, current_sid=current_sid, host=host)
    except (OSError, ValueError, RuntimeError) as exc:
        return _handoff_outcome("unavailable", reason=str(exc))


def _publish_handoff(store: SessionStore, *, current_sid: str, host: str) -> dict:
    handle = store.session(current_sid)
    _validate_session_location(handle)
    owned_session(store, current_sid, host)
    with handle._locked():
        handle, state, facts, origin = _owner_locked(store, current_sid, host)
        if state != "captured":
            return _handoff_outcome("local", reason="a capture-off session's handoff stays local")
        if facts.private:
            return _handoff_outcome("local", reason="a private session's handoff is never indexed")
        scope = _origin_scope(origin)
        if scope is None:
            return _handoff_outcome("unavailable", reason="the session's recorded cwd is not an available workspace")
        if _session_scope_privacy(handle, scope) != "public":
            return _handoff_outcome("unavailable", scope=scope,
                                    reason="resolvers could not read this save: its artifact context is unverifiable")
        _session_path(handle, "handoff.md", must_exist=True)
        recorded, start = _read_start(handle, scope)
        ref = {"kind": "handoff", "native_sid": current_sid, "relative_path": "handoff.md",
               "workflow_selector": HANDOFF_WORKFLOW}

        def mutate(index):
            _drop_private(store, index)
            existing = _handoff_slot(index)
            if existing is not None and existing != ref and not (recorded and reference_hash(existing) == start):
                return existing  # another session's save since this one opened: never replaced here
            if existing is None:
                index["refs"].append(ref)
            else:
                index["refs"][index["refs"].index(existing)] = ref
            return None

        _, kept = _index_transaction(store, scope, mutate)
    if kept is None:
        return _handoff_outcome("published", scope=scope, source_sid=current_sid, ref_hash=reference_hash(ref))
    reason = ("another session published its save here after this session opened" if recorded
              else "this session has no record of the pointer as it opened")
    named = kept["native_sid"] if _is_public(store, kept["native_sid"], scope) else None
    return _handoff_outcome("conflict", scope=scope, source_sid=named, reason=reason)


def _legacy_source(source: Path, store: SessionStore, fingerprint: str) -> Path:
    if not source.is_absolute():
        raise ContinuityError("legacy source must be an explicitly selected absolute path")
    resolved = source.resolve(strict=True)
    if resolved.is_relative_to(store.root.resolve(strict=False)):
        raise ContinuityError("legacy import cannot bypass session privacy with a store-internal source")
    if not resolved.is_file():
        raise ContinuityError("legacy source must be a regular file")
    with resolved.open("rb") as stream:
        data = stream.read(HANDOFF_LIMIT + 1)
    if len(data) > HANDOFF_LIMIT:
        raise ContinuityError("legacy source exceeds 1 MiB")
    if hashlib.sha256(data).hexdigest() != fingerprint:
        raise ContinuityError("legacy source changed after selection; select and fingerprint it again")
    return resolved


def _validate_import_receipt(handle: SessionHandle, relative: str, source: str, receipt: object) -> dict:
    """Validate a decoded receipt against its native owner and immutable path."""
    if (not isinstance(receipt, dict)
            or set(receipt) != {"version", "source_identity", "source_sha256", "imported_into", "decision"}
            or type(receipt["version"]) is not int or receipt["version"] != 1
            or receipt["source_identity"] != source
            or not isinstance(receipt["source_identity"], str)
            or not Path(receipt["source_identity"]).is_absolute()
            or not isinstance(receipt["source_sha256"], str)
            or not _SHA256_RE.fullmatch(receipt["source_sha256"])
            or not isinstance(receipt["imported_into"], dict)
            or set(receipt["imported_into"]) != {"native_sid", "provider"}
            or receipt["imported_into"]["native_sid"] != handle.sid
            or not isinstance(receipt["imported_into"]["provider"], str)
            or receipt["imported_into"]["provider"] not in _CONTEXT_PROVIDERS
            or receipt["decision"] not in ("initial", "reimport")):
        raise ContinuityError("legacy receipt is malformed or does not match its source/owner")
    key = hashlib.sha256(source.encode("utf-8")).hexdigest()
    if relative != f"artifacts/imports/{key}/{receipt['source_sha256']}.json":
        raise ContinuityError("legacy receipt path does not match its immutable fingerprint")
    _, facts, _ = _lifecycle(handle)
    context = _read_context(handle)
    provider = facts.agent_cli if facts else context["provider"] if context else None
    if provider != receipt["imported_into"]["provider"]:
        raise ContinuityError("legacy receipt provider does not match its owner")
    return receipt


def _import_receipt(handle: SessionHandle, relative: str, source: str) -> dict:
    path = _session_path(handle, relative, must_exist=True)
    if path.is_symlink():
        raise ContinuityError("import receipt is a symlink")
    with path.open("rb") as stream:
        raw = stream.read(INDEX_LIMIT + 1)
    try:
        receipt = json.loads(raw) if len(raw) <= INDEX_LIMIT else None
    except (ValueError, UnicodeError):
        receipt = None
    return _validate_import_receipt(handle, relative, source, receipt)


def _indexed_receipt(store: SessionStore, scope: dict, ref: dict) -> tuple[SessionHandle, dict]:
    owner = store.session(ref["receipt_native_sid"])
    _validate_session_location(owner)
    if _session_scope_privacy(owner, scope) != "public":
        raise ContinuityError("indexed receipt owner is private or unverifiable")
    path = _session_path(owner, ref["receipt_relative_path"], must_exist=True)
    if path.is_symlink():
        raise ContinuityError("indexed receipt is a symlink")
    with path.open("rb") as stream:
        raw = stream.read(INDEX_LIMIT + 1)
    try:
        value = json.loads(raw) if len(raw) <= INDEX_LIMIT else None
    except (ValueError, UnicodeError) as exc:
        raise ContinuityError("indexed receipt is malformed") from exc
    source = value.get("source_identity") if isinstance(value, dict) else None
    if (not isinstance(source, str) or not Path(source).is_absolute()
            or hashlib.sha256(source.encode("utf-8")).hexdigest() != ref["source_key_hash"]):
        raise ContinuityError("indexed receipt does not match its source key")
    receipt = _validate_import_receipt(owner, ref["receipt_relative_path"], source, value)
    _session_path(owner, "handoff.md", must_exist=True)
    return owner, receipt


def import_legacy(store: SessionStore, *, current_sid: str, host: str, scope: str | dict,
                  workflow: str, source: Path, source_sha256: str, decision: str,
                  content: str, expect: str | None = None) -> dict:
    """Copy a selected legacy input once, publishing provenance only after durable output."""
    handle, _, _, _ = _owner_locked(store, current_sid, host)
    canonical = _validate_scope(scope) if isinstance(scope, dict) else canonical_scope(scope)
    workflow = _workflow(workflow)
    if not isinstance(source_sha256, str) or not _SHA256_RE.fullmatch(source_sha256):
        raise ContinuityError("source-sha256 must be the selected source's SHA-256")
    if decision not in ("initial", "reimport"):
        raise ContinuityError("import decision must be initial or reimport")
    if expect is not None and (not isinstance(expect, str) or not _SHA256_RE.fullmatch(expect)):
        raise ContinuityError("expect must be a canonical reference SHA-256")
    _validate_handoff(content)
    selected = _legacy_source(source, store, source_sha256)
    source_identity = str(selected)
    source_key = hashlib.sha256(source_identity.encode("utf-8")).hexdigest()
    relative = f"artifacts/imports/{source_key}/{source_sha256}.json"
    ref = {"kind": "handoff", "native_sid": current_sid, "relative_path": "handoff.md",
           "workflow_selector": workflow}
    receipt_ref = {"source_key_hash": source_key, "receipt_native_sid": current_sid,
                   "receipt_relative_path": relative}
    receipt = {"version": 1, "source_identity": source_identity, "source_sha256": source_sha256,
               "imported_into": {"native_sid": current_sid, "provider": host}, "decision": decision}

    def result(status, owner, receipt_relative, selected_ref=None):
        return {"status": status, "source_sid": owner.sid,
                "handoff_path": _session_path(owner, "handoff.md", must_exist=True),
                "receipt_path": _session_path(owner, receipt_relative, must_exist=True),
                "reference_hash": reference_hash(selected_ref) if selected_ref else None}

    def persist():
        # Re-read the exact selected source immediately before durable publication.
        if _legacy_source(source, store, source_sha256) != selected:
            raise ContinuityError("legacy source identity changed after selection")
        target = _session_path(handle, "handoff.md", must_exist=False)
        if target.exists() and decision == "initial":
            with target.open("rb") as stream:
                previous = stream.read(HANDOFF_LIMIT + 1)
            if previous != content.encode("utf-8"):
                raise ContinuityError("initial import would replace an existing owned handoff")
        receipt_path = _session_path(handle, relative, must_exist=False)
        if receipt_path.exists() or receipt_path.is_symlink():
            previous = _import_receipt(handle, relative, source_identity)
            if previous["source_sha256"] != source_sha256:
                raise ContinuityError("immutable import receipt conflicts with selected source")
        else:
            ensure_dir(receipt_path.parent)
            _session_path(handle, relative, must_exist=False)
            atomic_write_json(receipt_path, receipt, durable=True)
        _replace_handoff(target, content)

    with handle._locked():
        handle, state, facts, origin = _owner_locked(store, current_sid, host)
        context = _read_context(handle)
        privacy = ("private" if facts.private else "public") if state == "captured" else (
            context["privacy"] if context and _scope_in_context(context, canonical) else "unavailable")
        if privacy == "unavailable":
            raise ContinuityError("manual import requires explicit artifact context privacy and scope")
        if privacy == "private":
            # Private provenance stays with its owner; no globally discoverable receipt.
            receipt_path = _session_path(handle, relative, must_exist=False)
            target = _session_path(handle, "handoff.md", must_exist=False)
            if receipt_path.exists() and target.exists():
                _import_receipt(handle, relative, source_identity)
                with target.open("rb") as stream:
                    if stream.read(HANDOFF_LIMIT + 1) == content.encode("utf-8"):
                        return result("already_imported", handle, relative)
            persist()
            return result("found", handle, relative)

        def mutate(index):
            if _legacy_source(source, store, source_sha256) != selected:
                raise ContinuityError("legacy source identity changed after selection")
            # Where every handoff reference was a private session's, the selected source is all that is left to go
            # on, so an automatic import of it needs no further decision.
            vacated = _drop_private(store, index)
            old_receipt = next((item for item in index["legacy_import_refs"]
                                if item["source_key_hash"] == source_key), None)
            existing = next((item for item in index["refs"]
                             if (item["kind"], item["workflow_selector"]) == ("handoff", workflow)), None)
            # Unverifiable canonical state is not permission to resurrect a legacy copy.
            for item in index["refs"]:
                owner = store.session(item["native_sid"])
                _validate_session_location(owner)
                if _session_scope_privacy(owner, canonical) != "public":
                    raise ContinuityError("canonical references are private, stale, or unverifiable")
                _reference_path(store, item)
            if old_receipt:
                owner, previous = _indexed_receipt(store, canonical, old_receipt)
                if previous["source_identity"] != source_identity:
                    raise ContinuityError("indexed legacy source identity changed")
                if previous["source_sha256"] == source_sha256:
                    return result("already_imported", owner, old_receipt["receipt_relative_path"])
                if decision != "reimport" and not vacated:
                    raise ContinuityError("changed legacy input requires an explicit reimport decision")
            elif index["refs"] and decision != "reimport" and not vacated:
                raise ContinuityError("canonical references already exist; automatic legacy import is disabled")
            if existing is None and expect is not None:
                raise ContinuityError("continuity reference changed; select it again")
            if existing and (expect is None or reference_hash(existing) != expect):
                raise ContinuityError("reimport requires the exact current reference hash")
            if existing:
                index["refs"][index["refs"].index(existing)] = ref
            else:
                index["refs"].append(ref)
            if old_receipt:
                index["legacy_import_refs"][index["legacy_import_refs"].index(old_receipt)] = receipt_ref
            else:
                index["legacy_import_refs"].append(receipt_ref)
            _valid_index(index, canonical)  # Reject full indexes before copying payloads.
            if (state == "captured" and not _origin_binds(origin, canonical)
                    and not _scope_in_context(context, canonical)):
                _write_context_locked(handle, host, canonical, "public")
            persist()
            return result("found", handle, relative, ref)

        _, imported = _index_transaction(store, canonical, mutate)
        return imported
