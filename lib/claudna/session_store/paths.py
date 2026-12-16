"""Where the session store lives on disk, and the rules for naming things in it.

Layout (spec §5)::

    ${CLAUDNA_STATE_DIR:-~/.claudna}/
      sessions/<sid>/
        lifecycle.jsonl   session.json   summary.json   consumers.json   .lock
        seg-001/  events.jsonl  segment.json  summary.json
      links/<pid>.json

Session ids come from the host and are treated as opaque, but they become path
components, so they are validated before any path is built from them.
"""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from .schema import is_instance

STATE_DIR_ENV = "CLAUDNA_STATE_DIR"
#: Set in every process clauDNA spawns (summarizer, its claude -p): nothing under it records.
CHILD_ENV = "CLAUDNA_SESSION_CHILD"
DEFAULT_STATE_DIR = "~/.claudna"
SCRATCH_LABEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", re.ASCII)
OPERATION_ID_RE = re.compile(r"op-[0-9a-f]{32}", re.ASCII)

#: Opaque, but safe as a single path component: no separators, no leading dot.
#: Always ``fullmatch`` with ``re.ASCII``: ``$`` also matches before a trailing
#: newline, and ``\d`` matches non-ASCII digits.
_SID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", re.ASCII)
_SEG_RE = re.compile(r"seg-([0-9]{3,})", re.ASCII)


class InvalidSessionId(ValueError):
    """A session id that cannot safely become a directory name."""


class InvalidStateDir(ValueError):
    """A store root that isn't an absolute path."""


class GrokIdentityError(ValueError):
    """The local Agents Window cannot prove ownership of its conversation."""

    def __init__(self, message: str, reason: str):
        super().__init__(message)
        self.reason = reason


def grok_session_id() -> str:
    """Verify the current conversation for both Delegate and private workflow artifacts."""
    sid = os.environ.get("CURSOR_CONVERSATION_ID")
    if os.environ.get("CURSOR_AGENT") != "1" or not sid:
        raise GrokIdentityError("use a Grok Build agent shell", "missing_native_identity")
    try:
        valid = str(uuid.UUID(sid)) == sid
    except ValueError:
        valid = False
    if not valid:
        raise InvalidSessionId("invalid Grok Build conversation ID")
    other_ids = ("CODEX_THREAD_ID", "CODEX_SESSION_ID", "CLAUDE_SESSION_ID",
                 "CLAUDE_CODE_SESSION_ID", "GROK_SESSION_ID")
    if any(os.environ.get(k) for k in other_ids):
        raise GrokIdentityError("conflicting host identity", "conflicting_native_identity")
    folder = Path(os.environ.get("CURSOR_AGENT_STORE_FILES_DIR", ""))
    if not folder.is_absolute() or not folder.is_dir() or sid not in folder.resolve().parts:
        raise GrokIdentityError("agent store does not match conversation", "unverified_agent_store")
    return sid


def validate_sid(sid: str) -> str:
    """Return ``sid`` unchanged, or raise :class:`InvalidSessionId`."""
    if not isinstance(sid, str) or not _SID_RE.fullmatch(sid):
        raise InvalidSessionId(f"invalid session id: {sid!r}")
    return sid


def state_root(env: dict[str, str] | None = None) -> Path:
    """Resolve the store root: ``$CLAUDNA_STATE_DIR``, else ``~/.claudna``.

    A relative ``$CLAUDNA_STATE_DIR`` is rejected: hooks run in the user's
    project, so it would put the store — captured text included — inside a
    repository where it can be committed.
    """
    env = os.environ if env is None else env
    configured = env.get(STATE_DIR_ENV)
    if configured:
        root = Path(configured)
        if configured.startswith("~") and configured != "~" and not configured.startswith("~/"):
            raise InvalidStateDir("only '~' or '~/…' home expansion is supported for the state root")
        if str(root) == "~" or str(root).startswith("~/"):
            home = env.get("HOME")
            if not home:
                raise InvalidStateDir("HOME is required to expand the default state root")
            root = Path(home) / str(root)[2:] if str(root).startswith("~/") else Path(home)
        return validate_root(root)
    home = env.get("HOME")
    if not home:
        raise InvalidStateDir("HOME is required when CLAUDNA_STATE_DIR is unset")
    return validate_root(Path(home) / ".claudna")


def validate_root(root: Path) -> Path:
    """Expand ``~`` and require an absolute path, however the root was supplied.

    Relative roots are rejected — from ``$CLAUDNA_STATE_DIR``, ``--root``, or
    code alike: hooks run in the user's project, so a relative root would put
    the store, captured text included, inside a repository that can be committed.
    """
    root = Path(root).expanduser()
    if not root.is_absolute():
        raise InvalidStateDir(f"the session store root must be an absolute path, got {str(root)!r}")
    return root


def validate_scratch_label(label: str) -> str:
    """Return an ASCII scratch label suitable for a directory prefix."""
    if not isinstance(label, str) or not SCRATCH_LABEL_RE.fullmatch(label):
        raise ValueError(f"invalid scratch label: {label!r}")
    return label


def validate_operation_id(operation_id: str) -> str:
    """Return a namespaced operation ID, or reject it before path construction."""
    if not isinstance(operation_id, str) or not OPERATION_ID_RE.fullmatch(operation_id):
        raise ValueError(f"invalid operation id: {operation_id!r}")
    return operation_id


def seg_dirname(index: int) -> str:
    """``3`` → ``seg-003``. Widens past 999 without breaking int parsing."""
    if not is_instance(index, int) or index < 1:
        raise ValueError(f"segment index must be an int >= 1, got {index!r}")
    return f"seg-{index:03d}"


def parse_seg_dirname(name: str) -> int | None:
    """``seg-003`` → ``3``; anything else → ``None``.

    Only the canonical spelling counts (``seg_dirname(i) == name``), so
    ``seg-0002`` or ``seg-02`` can never claim index 2 beside ``seg-002``.
    """
    m = _SEG_RE.fullmatch(name)
    if m and int(m[1]) >= 1 and seg_dirname(int(m[1])) == name:
        return int(m[1])
    return None


@dataclass(frozen=True)
class SegmentPaths:
    """Files belonging to one segment directory."""

    dir: Path

    @property
    def events(self) -> Path:
        return self.dir / "events.jsonl"

    @property
    def segment_json(self) -> Path:
        return self.dir / "segment.json"

    @property
    def summary(self) -> Path:
        return self.dir / "summary.json"

    @property
    def summarize_lock(self) -> Path:
        """The segment's single-flight lock: one summarizer at a time, and retention waits for it."""
        return self.dir / ".summarize.lock"


@dataclass(frozen=True)
class SessionPaths:
    """Files belonging to one session directory."""

    root: Path
    sid: str

    @property
    def dir(self) -> Path:
        return self.root / "sessions" / self.sid

    @property
    def lifecycle(self) -> Path:
        return self.dir / "lifecycle.jsonl"

    @property
    def session_json(self) -> Path:
        return self.dir / "session.json"

    @property
    def scratch(self) -> Path:
        return self.dir / "scratch"

    @property
    def artifacts(self) -> Path:
        return self.dir / "artifacts"

    @property
    def handoff(self) -> Path:
        return self.dir / "handoff.md"

    @property
    def hooks(self) -> Path:
        return self.dir / "hooks"

    @property
    def delegation(self) -> Path:
        return self.dir / "delegation"

    def delegation_record(self, job_id: str) -> Path:
        """Return a delegation record path for a safe single-component job ID."""
        if not isinstance(job_id, str) or not _SID_RE.fullmatch(job_id):
            raise ValueError(f"invalid delegation job id: {job_id!r}")
        return self.delegation / f"{job_id}.json"

    def archived_indices(self) -> list[int]:
        """The indices of retired segments whose summary was archived, ascending (a directory listing, no reads)."""
        archive = self.dir / "summaries"
        if not archive.is_dir():
            return []
        found = (parse_seg_dirname(p.stem) for p in archive.iterdir() if p.suffix == ".json")
        return sorted(i for i in found if i is not None)

    HUSK_PREFIX = ".retired-"  #: a retired segment's directory, renamed out of the namespace until it is deleted

    def husk(self, index: int, tag: str) -> Path:
        return self.dir / f"{self.HUSK_PREFIX}{seg_dirname(index)}-{tag}"

    def husks(self) -> list[Path]:
        return sorted(self.dir.glob(f"{self.HUSK_PREFIX}seg-*")) if self.dir.is_dir() else []

    def archived_summary(self, index: int) -> Path:
        """Where a retired segment's summary is kept (retention, phase 6): the rollup reads it from here."""
        return self.dir / "summaries" / f"{seg_dirname(index)}.json"

    @property
    def consumers(self) -> Path:
        return self.dir / "consumers.json"

    @property
    def lock(self) -> Path:
        return self.dir / ".lock"

    def segment(self, index: int) -> SegmentPaths:
        return SegmentPaths(dir=self.dir / seg_dirname(index))

    def segment_indices(self) -> list[int]:
        """Existing segment indexes, ascending. The directories are the truth."""
        if not self.dir.is_dir():
            return []
        found = (parse_seg_dirname(p.name) for p in self.dir.iterdir() if p.is_dir())
        return sorted(i for i in found if i is not None)


def session_ids(root: Path) -> list[str]:
    """Every valid session id under ``root``, sorted. Anything else in ``sessions/`` is ignored."""
    sessions = root / "sessions"
    if not sessions.is_dir():
        return []
    return sorted(p.name for p in sessions.iterdir() if p.is_dir() and _SID_RE.fullmatch(p.name))


def session_paths(sid: str, root: Path | None = None) -> SessionPaths:
    """Paths for ``sid`` under ``root`` (default: :func:`state_root`)."""
    return SessionPaths(root=state_root() if root is None else root, sid=validate_sid(sid))


def owned_path(paths: SessionPaths, kind: str) -> Path:
    """Pure lookup of a named path owned by a native session."""
    members = {
        "scratch": paths.scratch,
        "artifacts": paths.artifacts,
        "handoff": paths.handoff,
        "hooks": paths.hooks,
        "delegation": paths.delegation,
    }
    try:
        return members[kind]
    except (KeyError, TypeError):
        raise ValueError(f"unknown session-owned path kind: {kind!r}") from None


def operation_path(root: Path, operation_id: str) -> Path:
    """Pure lookup of an explicitly namespaced standalone operation root."""
    return validate_root(root) / "operations" / validate_operation_id(operation_id)

