"""The write API: append events to a session and keep its projections current.

Every mutation takes the session's exclusive lock, appends exactly one event,
then re-projects what that event touched (:func:`session_store.project.refresh`)
— so two hook processes racing on one session can never leave a projection that
reflects fewer events than the log holds.

A session directory is created in exactly one place, :meth:`SessionHandle._locked`,
on the session's first write. That deliberately includes writes that arrive before
``session.opened`` (a missed SessionStart): those events land and project as
``status: "unknown"`` rather than being dropped.

Hook adapters call this module; they never write store files themselves.
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import shutil
from pathlib import Path
from typing import Iterator

from . import events as ev
from .fsio import (DIR_MODE, append_jsonl, append_jsonl_many, atomic_write_json, ensure_dir, exclusive_lock,
                   file_size, read_json)
from .paths import SessionPaths, grok_session_id, session_ids, session_paths, state_root, validate_root
from .project import (
    Log,
    SESSION_SCHEMA,
    RebuildReport,
    by_segment,
    fold_boundary,
    load_lifecycle,
    load_activity,
    next_segment_index,
    private_segment,
    read_projection,
    rebuild,
    refresh,
    segment_states,
    segment_transcript_paths,
    session_facts,
    transcript_path_of,
)


class StoreError(RuntimeError):
    """An operation that the store's invariants forbid (e.g. activity with no segment)."""


class NotAppendable(StoreError):
    """The event has nowhere to go: no segment yet, or a closed session. Expected for async activity hooks."""


class DamagedConsumers(StoreError, ValueError):
    """The stored watermarks cannot be trusted. Readers and writers must stop."""


def captured_lifecycle(log: Log) -> bool:
    return log.projected_from["skipped"] == 0 and any(e["kind"] == "session.opened" for e in log.events)


def capture_state(paths: SessionPaths) -> str:
    """Classify capture evidence without changing the physical ``exists`` predicate.

    A valid opening in a parseable lifecycle is the capture authority. Before
    that opening, store-shaped remnants remain partial/corrupt; directories
    containing only owner artifacts are artifact-only. Captured sessions do
    not scan activity logs or projections on metadata-only paths.
    """
    if not paths.dir.is_dir():
        return "absent"
    lifecycle = load_lifecycle(paths)
    if captured_lifecycle(lifecycle):
        return "captured"
    malformed = lifecycle.projected_from["skipped"] > 0
    remnants = paths.lifecycle.exists()
    projections = [paths.session_json, paths.dir / "summary.json"]
    for index in paths.segment_indices():
        segment = paths.segment(index)
        remnants |= segment.events.exists()
        projections.extend((segment.segment_json, segment.summary))
        activity = load_activity(paths, index)
        malformed |= activity.projected_from["skipped"] > 0
    projections.extend(paths.archived_summary(i) for i in paths.archived_indices())
    for path in projections:
        if path.exists():
            remnants = True
            projection = read_json(path)
            if not isinstance(projection, dict):
                malformed = True
    if malformed:
        return "corrupt"
    return "partial" if remnants else "artifact-only"


def delegation_histories(events: list[dict]) -> dict[str, list[dict]]:
    """Keep each job's native links and observations together, in log order."""
    histories = {}
    for event in events:
        data = event["data"]
        if (event["kind"] == "delegation.updated"
                or (event["kind"] == "session.child_linked" and data.get("relation") == "delegation")):
            histories.setdefault(data["job_id"], []).append(data)
    return histories


def delegation_conflict(history: list[dict]) -> bool:
    """A cleanup or decision must describe the same worker and result as the finish."""
    finishes = [d for d in history if d.get("phase") == "finished"]
    decisions = [d for d in history if d.get("phase") in ("accepted", "rejected")]
    if not finishes:
        return bool(decisions)  # A job may still be running or have only operator cleanup.
    if len(finishes) != 1 or len(decisions) > 1:
        return True
    finish = finishes[0]
    for data in history:
        if data.get("relation") == "delegation":
            if (data["child_agent_cli"], data["child_sid"]) != (finish["provider"], finish["child_sid"]):
                return True
        elif data["phase"] == "started":
            if data["provider"] != finish["provider"] or data.get("simplify") != finish.get("simplify"):
                return True
        elif any(data.get(k) != finish.get(k)
                 for k in ("provider", "child_sid", "exit_code", "outcome", "permission_denials", "simplify")):
            return True
    return False


class SessionHandle:
    """All reads and writes for one session id."""

    def __init__(self, paths: SessionPaths):
        self.paths = paths

    @property
    def sid(self) -> str:
        return self.paths.sid

    def exists(self) -> bool:
        return self.paths.dir.is_dir()

    def capture_state(self) -> str:
        """Return the lifecycle evidence state; ``exists`` remains physical."""
        return capture_state(self.paths)

    def current_segment(self) -> int | None:
        """The highest existing segment index — the only one that can be open.

        The store enforces that: :meth:`open_segment` seals an unsealed
        predecessor before opening the next segment.
        """
        indices = self.paths.segment_indices()
        return indices[-1] if indices else None

    # ── generic append ──────────────────────────────────────────────────────

    def _locked(self):
        """The session lock — creating the session directory on first write.

        The lock file lives in that directory and is never removed, so every
        writer contends on one inode. A call that would be refused therefore
        checks before it gets here when the session doesn't exist yet
        (:meth:`_refuse_first_write`): a refused call never makes a directory.
        """
        ensure_dir(self.paths.dir)
        return exclusive_lock(self.paths.lock)

    @contextlib.contextmanager
    def segment_lock(self, index: int) -> Iterator[str]:
        """Try segment ``index``'s single-flight lock without waiting: yield ``taken``, ``busy`` or ``missing``.

        The summarizer holds it while it works, and retention holds it while it
        retires the segment, removing the directory (and so the lock file) under
        it. ``missing`` covers both orders: the directory was already gone, or
        it went while this caller waited to open the lock.
        """
        seg = self.paths.segment(index)
        with contextlib.ExitStack() as stack:
            try:
                taken = stack.enter_context(exclusive_lock(seg.summarize_lock, blocking=False))
            except OSError as exc:  # the directory went (or is going) as the lock was opened
                if exc.errno not in (errno.ENOENT, errno.EINVAL, errno.ENOTDIR):
                    raise
                taken = None
            yield "missing" if taken is None or (taken and not seg.dir.is_dir()) else "taken" if taken else "busy"

    def retire_segment(self, index: int, reason: str, *, logged: bool = False) -> bool:
        """Retire segment ``index`` (retention): log ``segment.retired``, take its directory out of the namespace.

        The caller holds the segment's lock (no summarizer is writing) and has
        already archived its summary, durably. Under the session lock, so no
        hook's refresh can recreate a file in the directory as it goes: the
        event is logged unless ``logged`` (the caller's snapshot shows an
        interrupted earlier retirement), then the directory is renamed (atomic)
        to a husk, deleted after the lock is released. Returns whether this
        call logged the retirement.
        """
        seg = self.paths.segment(index)
        with self._locked():
            if not seg.dir.is_dir():
                return False
            if not logged:
                self._append_locked("segment.retired", {"reason": reason}, seg=index)
            husk = self.paths.husk(index, os.urandom(4).hex())
            os.replace(seg.dir, husk)
        shutil.rmtree(husk, ignore_errors=True)  # a failure leaves a husk outside the namespace: swept later
        return not logged

    def _refuse_first_write(self, kind: str, data: dict, *, seg: int | None) -> None:
        """For a session with no directory: raise now whatever the locked append would refuse."""
        if self.exists():
            return  # decided under the lock, as always
        if ev.REGISTRY[kind].seg:  # a session with no directory has no segment
            if seg is None or ev.REGISTRY[kind].log == ev.ACTIVITY:
                raise NotAppendable(f"session {self.sid} has no segment for {kind}")
            raise StoreError(f"segment {seg} does not exist for session {self.sid}")
        ev.check_data(kind, ev.cap_text(kind, data))

    def append(self, kind: str, data: dict, *, seg: int | None = None) -> dict:
        """Append one event to the log its kind belongs to, then re-project.

        A segment-scoped kind with ``seg=None`` goes to the current segment,
        resolved under the lock so a concurrent ``open_segment`` can't slip in.
        """
        spec = ev.REGISTRY.get(kind)
        if spec is None:
            raise ev.EventError(f"unknown event kind: {kind}")
        self._refuse_first_write(kind, data, seg=seg)
        with self._locked():
            current = None
            if spec.seg and (seg is None or spec.log == ev.ACTIVITY):
                current = self.current_segment()  # one directory listing, reused below
                if seg is None:
                    if current is None:
                        raise NotAppendable(f"session {self.sid} has no segment for {kind}")
                    seg = current
            return self._append_locked(kind, data, seg=seg, current=current)

    def record_summary(self, index: int, kind: str, data: dict, *, artifact: dict | None = None,
                       screened: dict | None = None) -> bool:
        """Recheck privacy at the write boundary, including after a slow model call.

        The worker owns the segment lock. SessionEnd and privacy changes use
        the session lock, so keep it through artifact and event publication.
        """
        with self._locked():
            lifecycle = load_lifecycle(self.paths).events
            if private_segment(by_segment(lifecycle)[index]):
                return False
            facts = session_facts(lifecycle)
            if facts.private or (kind == "summary.skipped" and data["reason"] == "private"):
                self._append_locked("summary.skipped", {"reason": "private"}, seg=index)
                return False
            # A worker can finish between SessionEnd's re-seal and a disabled
            # skip. Keep a valid result for that exact range, under this lock.
            if (kind == "summary.skipped" and facts.agent_cli == "codex"
                    and self.boundary(index, lifecycle).summary["status"] == "done"
                    and any(s.index == index and s.summary == "done"
                            for s in segment_states(self.paths, lifecycle))):
                return False
            if artifact is not None:
                atomic_write_json(self.paths.segment(index).summary, artifact)
            if screened:
                self._append_locked("summary.screened", screened, seg=index)
            self._append_locked(kind, data, seg=index)
            return True

    def record_skill_start(self, data: dict) -> str:
        """Best-effort Codex procedure entry; never create a session or wait for its lock.

        Privacy/host/status are checked under the same lock as the append. No
        lifecycle, summary, harvest or transcript operation is started here.
        """
        if not self.exists():
            return "ignored: session unavailable"
        with exclusive_lock(self.paths.lock, blocking=False) as taken:
            if not taken:
                return "ignored: session busy"
            facts = session_facts(load_lifecycle(self.paths).events)
            if facts.status != "open" or facts.private or facts.agent_cli != "codex":
                return "ignored: session closed, private or not codex"
            index = self.current_segment()
            if index is None:
                return "ignored: no segment"
            self._append_locked("skill.invoked", data, seg=index, current=index)
        return "recorded: agent procedure start (execution and task outcome unknown)"

    def _append_locked(self, kind: str, data: dict, *, seg: int | None, current: int | None = None) -> dict:
        """Append and re-project; the caller holds the session lock.

        Any segment-scoped event requires its segment directory to exist (only
        :meth:`open_segment` creates segments). Activity is accepted only into
        the *current* segment of a session that isn't closed: a superseded or
        closed segment's log is frozen. A current segment that is sealed still
        accepts activity — a blocked compaction seals at PreCompact, work goes
        on, and the next PreCompact re-seals with a later end.
        """
        event = ev.make_event(kind, self.sid, data, seg=seg)
        if ev.REGISTRY[kind].log == ev.ACTIVITY:
            if self._current_session().get("private"):
                raise NotAppendable(f"session {self.sid} is private")
            current = current if current is not None else self.current_segment()
            if seg != current:  # the current segment's directory exists by definition
                state = "is superseded; its log is frozen" if self.paths.segment(seg).dir.is_dir() else "does not exist"
                raise StoreError(f"segment {seg} of session {self.sid} {state}")
            if self._current_session()["status"] == "closed":
                raise NotAppendable(f"session {self.sid} is closed; its logs are frozen")
            log = self.paths.segment(seg).events
        else:
            if seg is not None and not self.paths.segment(seg).dir.is_dir():
                raise StoreError(f"segment {seg} does not exist for session {self.sid}")
            log = self.paths.lifecycle
        bytes_before = file_size(log)
        # Lifecycle events fix byte ranges and are a handful per session: fsynced.
        # Activity lines are derived tallies: a crash may lose one (spec §11.11).
        append_jsonl(log, event, durable=log == self.paths.lifecycle)
        refresh(self.paths, event, bytes_before=bytes_before)
        return event

    def _current_session(self) -> dict:
        """``session.json``, rebuilt first if it doesn't reflect the whole lifecycle log.

        A stale ``session.json`` means a lifecycle refresh was lost (a killed
        hook), so every projection derived from the lifecycle — including the
        current segment's status and range — may be stale too. Rebuilding here
        heals them once, instead of letting activity appends carry stale
        segment fields forward or re-fold the log on every append.
        """
        projected = read_projection(self.paths.session_json, SESSION_SCHEMA,
                                    bytes_before=file_size(self.paths.lifecycle))
        if projected is None:
            rebuild(self.paths)
            projected = read_projection(self.paths.session_json, SESSION_SCHEMA)
        return projected

    # ── lifecycle verbs (thin, named wrappers over append) ──────────────────

    def open_session(
        self,
        source: str,
        *,
        actor: dict,
        origin: dict,
        transcript_path: str | None,
        parent_sid: str | None = None,
        chain_id: str | None = None,
        claude_pid: int | None = None,
        harvest: dict | None = None,
        agent_cli: str | None = None,
        summary_enabled: bool | None = None,
        capture_prompts: bool | None = None,
    ) -> dict:
        """Record ``session.opened``. A session with no parent is its own chain root.

        ``claude_pid`` (the owning Claude Code process), ``harvest`` (this
        session's own ``{enabled, vault}``) and ``agent_cli`` (the agent CLI that
        opened it: ``claude``, ``codex``) are optional, recorded by the hook; a
        log written before 0.27 has no ``agent_cli`` and reads as ``claude``.
        """
        data = {
            "source": source,
            "parent_sid": parent_sid,
            "chain_id": chain_id or self.sid,
            "actor": actor,
            "origin": origin,
            "transcript_path": transcript_path,
        }
        if claude_pid is not None:
            data["claude_pid"] = claude_pid
        if harvest is not None:
            data["harvest"] = harvest
        if agent_cli is not None:
            data["agent_cli"] = agent_cli
        if summary_enabled is not None:
            data["summary_enabled"] = summary_enabled
        if capture_prompts is not None:
            data["capture_prompts"] = capture_prompts
        return self.append("session.opened", data)

    def bind_grok_coordinator(self, cwd: str) -> None:
        """Record first use of a verified Agents Window conversation, without a transcript or segment."""
        with self._locked():
            if self.capture_state() == "artifact-only" and not self.paths.lifecycle.is_symlink():
                self._append_locked("session.opened", {
                    "source": "delegate", "parent_sid": None, "chain_id": self.sid,
                    "actor": {"kind": "interactive", "entrypoint": "grok-build-agents",
                              "fleet": None, "bot_id": None, "bot_name": None, "model": None},
                    "origin": {"cwd": cwd, "repo": None, "branch": None, "head": None},
                    "agent_cli": "grok-build", "transcript_path": None,
                    "capture_prompts": False, "summary_enabled": False,
                }, seg=None)
                return
            log = load_lifecycle(self.paths)
            if not captured_lifecycle(log) or session_facts(log.events).agent_cli != "grok-build":
                raise StoreError("cannot bind Grok Build to conflicting or damaged parent history")

    def boundary(self, index: int, lifecycle: list[dict] | None = None):
        """Segment ``index``'s open/seal boundary, folded from the lifecycle log."""
        events = load_lifecycle(self.paths).events if lifecycle is None else lifecycle
        return fold_boundary(by_segment(events)[index])

    def open_segment(self, opened_by: str, start: int) -> int:
        """Create the next segment and record ``segment.opened``; return its index.

        Under the lock:

        * a ``"compact"`` segment starts where its predecessor's last seal ended
          (spec §4.2) — ``start`` is only the fallback for a missed PreCompact.
          Resolving it here, under the lock, means a concurrent re-seal can't
          slip between reading the seal and opening the segment;

        * the index is one past every index the session has *ever* used — the
          directories and every ``segment.opened`` in the log — so a segment
          deleted by retention never has its index (and its old lifecycle
          events) inherited by a new one;
        * a rejected call changes nothing: arguments are validated before the
          predecessor is sealed or a directory is made;
        * an unsealed predecessor is sealed first, ``sealed_by`` ``"compact"``
          or ``"resume"`` — a missed PreCompact or a lost SessionEnd can't leave
          two open. Its end is this segment's start when both share a
          transcript; when a resume moved to a new transcript file, the new
          start means nothing in the old file, so the end is the old
          transcript's size (never before the predecessor's own start).
        """
        ev.check_data("segment.opened", {"opened_by": opened_by, "start": start})  # before any side effect
        with self._locked():
            lifecycle = load_lifecycle(self.paths).events
            if session_facts(lifecycle).status == "closed":  # the root of the 0.22 bug: a closed session's segments
                raise StoreError(f"session {self.sid} is closed; a resume reopens it first")  # are final
            previous = self.current_segment()
            if previous is not None:
                before = self.boundary(previous, lifecycle)
                if before.sealed and opened_by == "compact":
                    start = before.last_seal["data"]["end"]
                if not before.sealed:
                    old_path = segment_transcript_paths(lifecycle)[previous]
                    same_file = old_path == transcript_path_of(lifecycle)
                    end = start if same_file or not old_path else file_size(old_path)
                    self._append_locked("segment.sealed", {
                        "end": max(end, before.start or 0),
                        "sealed_by": "compact" if opened_by == "compact" else "resume",
                        "trigger": None,
                    }, seg=previous)
            index = next_segment_index(self.paths)
            self.paths.segment(index).dir.mkdir(mode=DIR_MODE)
            self._append_locked("segment.opened", {"opened_by": opened_by, "start": start}, seg=index)
            return index

    def seal_segment(
        self,
        end: int,
        sealed_by: str,
        *,
        index: int | None = None,
        trigger: str | None = None,
        clamp: bool = False,
    ) -> dict:
        """Record ``segment.sealed`` for ``index`` (default: current). Safe to repeat.

        Under the lock: the default index is resolved there, and ``end`` may not
        precede the segment's ``start`` — an inverted range would hand the
        summarizer nonsense. ``clamp=True`` raises ``end`` to the start instead
        of refusing: for a hook whose transcript size is unknown or behind.
        """
        if not self.exists():
            raise StoreError(f"session {self.sid} has no segment to seal")
        with self._locked():
            target = index if index is not None else self.current_segment()
            if target is None:
                raise StoreError(f"session {self.sid} has no segment to seal")
            start = self.boundary(target).start or 0
            if clamp:
                end = max(end, start)
            if end < start:
                raise StoreError(f"segment {target} starts at {start}; cannot seal it at {end}")
            return self._append_locked("segment.sealed", {"end": end, "sealed_by": sealed_by, "trigger": trigger},
                                       seg=target)

    def close_session(self, reason: str) -> dict:
        return self.append("session.closed", {"reason": reason})

    def end_session(self, end: int, reason: str, *, sealed_by: str = "session_end") -> int | None:
        """Seal the current segment at ``end`` (clamped to its start) and close the session: one locked step.

        Both lifecycle lines go down in one fsynced write, before either is
        projected, so a hook killed mid-way (a bot stop tears its session down
        while SessionEnd runs) leaves the session either still open or sealed
        *and* closed, never sealed but open. Returns the index sealed, or
        ``None`` when the session had no segment.
        """
        if not self.exists():
            raise StoreError(f"session {self.sid} is not open")
        with self._locked():
            index = self.current_segment()
            events = []
            if index is not None:
                end = max(end, self.boundary(index).start or 0)
                events.append(ev.make_event("segment.sealed", self.sid,
                                            {"end": end, "sealed_by": sealed_by, "trigger": None}, seg=index))
            events.append(ev.make_event("session.closed", self.sid, {"reason": reason}))
            bytes_before = file_size(self.paths.lifecycle)
            append_jsonl_many(self.paths.lifecycle, events, durable=True)
            # The first event: its segment is re-folded, and session.json folds the whole log, close included.
            refresh(self.paths, events[0], bytes_before=bytes_before)
            return index

    def close_abandoned(self, *, owner_pid: int | None = None) -> int | None:
        """Seal the open segment at its transcript's size and close as ``abandoned``: one locked step.

        For a session whose SessionEnd never ran (``unclosed.py``). Everything is
        decided under the lock, so a ``resume`` can't slip in between the check
        and the writes: the session must still be open and, given ``owner_pid``,
        still owned by that (dead) process. Returns the index it sealed, or
        ``None`` when no segment was left unsealed.
        """
        if not self.exists():
            raise StoreError(f"session {self.sid} is not open")
        with self._locked():
            lifecycle = load_lifecycle(self.paths).events
            facts = session_facts(lifecycle)
            if facts.status != "open":
                raise StoreError(f"session {self.sid} is not open")
            if owner_pid is not None and facts.claude_pid != owner_pid:
                raise StoreError(f"session {self.sid} was resumed by another process; left open")
            sealed = self._seal_open_locked(lifecycle)
            self._append_locked("session.closed", {"reason": "abandoned"}, seg=None)
            return sealed

    def _seal_open_locked(self, lifecycle: list[dict]) -> int | None:
        """Seal the current segment at its transcript's size as ``abandoned``, if it is unsealed; the lock is held."""
        index = self.current_segment()
        if index is None:
            return None
        boundary = self.boundary(index, lifecycle)
        if boundary.sealed:
            return None
        end = max(file_size(segment_transcript_paths(lifecycle)[index]), boundary.start or 0)
        self._append_locked("segment.sealed", {"end": end, "sealed_by": "abandoned", "trigger": None}, seg=index)
        return index

    def seal_after_close(self) -> int | None:
        """Seal, as ``abandoned``, a *closed* session's last segment left unsealed; the index sealed, or ``None``.

        A repair: 0.22 could open a segment after a close (since refused), and
        such a segment is never final, so it would never be summarized,
        exported or retired. Decided under the lock; idempotent.
        """
        if not self.exists():
            return None
        with self._locked():
            lifecycle = load_lifecycle(self.paths).events
            if session_facts(lifecycle).status != "closed":
                return None
            return self._seal_open_locked(lifecycle)

    def _append_once(self, kind: str, data: dict, key: tuple[str, ...], *, parent_agent_cli: str | None = None) -> dict:
        """Replay a delegation transition under the same lock as its durable append."""
        data = ev.cap_text(kind, data)
        ev.check_data(kind, data)
        if not self.exists():
            raise StoreError("delegation requires an existing parent session")
        with self._locked():
            log = load_lifecycle(self.paths)
            events = log.events
            if not captured_lifecycle(log):
                raise StoreError("delegation requires intact captured parent history")
            facts = session_facts(events)
            provider = facts.agent_cli
            if parent_agent_cli is not None and provider != parent_agent_cli:
                raise StoreError("delegation parent provider changed")
            if kind == "delegation.updated" and provider == data["provider"] and not data.get("simplify"):
                raise StoreError("parent and worker must have different providers")
            decision = kind == "delegation.updated" and data["phase"] in ("accepted", "rejected")
            if kind == "delegation.updated" and (decision or data["phase"] == "cleaned"):
                # Recheck under the writer lock. A restore must not transfer
                # cleanup or an assessment to a different observed worker.
                job_events = [e for e in events if e["kind"] == kind
                              and e["data"]["job_id"] == data["job_id"]]
                finishes = [e["data"] for e in job_events if e["data"]["phase"] == "finished"]
                expected = {**data, "phase": "finished", "cleanup": "pending", "summary": ""}
                if finishes != [expected]:
                    raise StoreError("delegation requires one matching observed finish")
            if decision:
                if delegation_conflict(delegation_histories(events)[data["job_id"]]):
                    raise StoreError("conflicting delegation history")
                for event in job_events:
                    prior = event["data"]
                    if prior["phase"] in ("accepted", "rejected"):
                        if prior != {**data, "cleanup": prior["cleanup"]}:
                            raise StoreError("conflicting delegation decision")
                        return event  # Cleanup is independent of a parent's decision.
            for event in events:
                if event["kind"] == kind and all(event["data"].get(k) == data.get(k) for k in key):
                    if event["data"] != data:
                        raise StoreError("conflicting delegation replay")
                    return event
            # Serialize a new Codex admission with SessionEnd. A previously
            # admitted job may still replay, finish and settle after closure.
            if (kind == "delegation.updated" and data["phase"] == "started"
                    and provider == "codex" and facts.status == "closed"):
                raise NotAppendable("Codex parent session is closed")
            return self._append_locked(kind, data, seg=None)

    def link_child(self, child_sid: str, *, relation: str = "continuation", child_agent_cli: str | None = None,
                   job_id: str | None = None, parent_agent_cli: str | None = None) -> dict:
        if relation == "continuation":
            return self.append("session.child_linked", {"child_sid": child_sid})
        if relation != "delegation" or child_agent_cli not in ev.AGENT_CLIS or not job_id or not child_sid:
            raise StoreError("delegation edge requires provider, native child ID and job ID")
        from .paths import validate_sid

        validate_sid(child_sid)
        return self._append_once("session.child_linked", {
            "child_sid": child_sid, "relation": relation, "child_agent_cli": child_agent_cli, "job_id": job_id,
        }, ("job_id", "relation"), parent_agent_cli=parent_agent_cli)

    def set_private(self, private: bool, *, by: str = "user") -> dict:
        return self.append("session.privacy_set", {"private": private, "by": by})

    def _consumer_document(self) -> dict:
        try:
            doc = json.loads(self.paths.consumers.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"schema": "claudna.consumers/1", "sid": self.sid, "consumers": {}}
        except ValueError as exc:
            raise DamagedConsumers("cannot read damaged consumers.json") from exc
        if (not isinstance(doc, dict) or doc.get("schema") != "claudna.consumers/1"
                or doc.get("sid") != self.sid or not isinstance(doc.get("consumers"), dict)):
            raise DamagedConsumers("invalid consumers.json document")
        for entry in doc["consumers"].values():
            if not isinstance(entry, dict) or type(entry.get("through_seg")) is not int or entry["through_seg"] < 0:
                raise DamagedConsumers("invalid consumers.json cursor")
        return doc

    def cursor(self, consumer: str) -> int:
        """How far ``consumer`` has taken this session's segments (``consumers.json``, spec §6.8); 0 if never."""
        return self._consumer_document()["consumers"].get(consumer, {}).get("through_seg", 0)

    def ack(self, consumer: str, through: int) -> None:
        """Record, under the lock, that ``consumer`` has taken every segment up to ``through``.

        The one writer of ``consumers.json``: harvest and ``session export
        --ack`` both come through here. A cursor never moves back. The write is
        fsynced: the acks are the one file ``rebuild`` can't regenerate (no log
        records them), and a lost ack re-exports or re-harvests work.
        """
        with self._locked():
            doc = self._consumer_document()
            if through > doc["consumers"].get(consumer, {}).get("through_seg", 0):
                doc["consumers"][consumer] = {"through_seg": through, "acked_at": ev.now_ts()}
                atomic_write_json(self.paths.consumers, doc, durable=True)

    def rebuild(self) -> RebuildReport:
        """Regenerate projections from the logs (read-only with respect to logs)."""
        with self._locked():
            return rebuild(self.paths)


def record_delegation(parent: SessionHandle, job_id: str, phase: str, data: dict) -> dict:
    """One parent-observed transition; no transcript, phantom child or vault write."""
    from claudna.redact import redact_strings

    return parent._append_once("delegation.updated", {
        **redact_strings(data), "job_id": job_id, "phase": phase,
    }, ("job_id", "phase"))


class SessionStore:
    """Entry point: resolves the store root once, hands out session handles."""

    def __init__(self, root: Path | None = None):
        self.root = state_root() if root is None else validate_root(root)

    def session(self, sid: str) -> SessionHandle:
        return SessionHandle(session_paths(sid, self.root))

    def session_ids(self) -> list[str]:
        # Preserve the physical enumeration contract. Each caller that needs
        # captured sessions applies capture_state explicitly.
        return session_ids(self.root)



def owned_session(store: SessionStore, sid: str, host: str) -> SessionHandle:
    """Validate an explicit native owner before manual artifact access.

    The caller obtains the native ID through its qualified host surface. A CLI
    argument is not itself evidence of that delivery. Available native process
    identity and retained lifecycle metadata must agree; neither cwd nor an
    operation allocation is a substitute. This function performs no writes.
    """
    from .project import load_lifecycle, session_facts

    handle = store.session(sid)  # exact component validation, never normalization
    if host not in ev.ARTIFACT_PROVIDERS:
        raise ValueError("unsupported artifact owner provider")
    if sid in ("SID", "SESSION_ID", "native-sid", "native-session-id"):
        raise ValueError("a verified native session ID is required")
    if host == "grok-build" and grok_session_id() != sid:
        raise ValueError("session does not match the native Grok Build conversation")
    variables = {"claude": ("CLAUDE_SESSION_ID",),
                 "codex": ("CODEX_THREAD_ID", "CODEX_SESSION_ID"), "cursor": (), "grok-build": ()}[host]
    if any(os.environ.get(key) and os.environ[key] != sid for key in variables):
        raise ValueError("conflicting native session identity")
    if handle.exists():
        lifecycle = load_lifecycle(handle.paths)
        opened = any(event["kind"] == "session.opened" for event in lifecycle.events)
        if opened and session_facts(lifecycle.events).agent_cli != host:
            raise ValueError("provider does not match recorded session owner")
        if handle.capture_state() not in ("artifact-only", "captured"):
            raise ValueError("session lifecycle is partial or corrupt; preserve it for inspection")
    return handle

