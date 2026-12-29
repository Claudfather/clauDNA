"""Filesystem primitives: private dirs, atomic JSON writes, JSONL append/read, locks.

Everything the store writes is private to the user (dirs ``0700``, files
``0600``). Projections are written temp-then-``os.replace`` so a reader never
sees a torn file; they are rebuildable, so they are not fsynced (``consumers.json``,
which no log can regenerate, is written ``durable=True``). Logs are the truth:
appended one JSON object per line, fsynced by default. Callers whose lines are
derivable pass ``durable=False``: the store's activity logs (only lifecycle
events are fsynced), telemetry and the runs log. A reader tolerates
a torn final line (a writer killed mid-append) by skipping it, and the next
append first terminates that fragment so the torn write can't swallow a good one.

Writers never create directories: the store creates them explicitly (the
session directory on first write, a segment directory in ``open_segment``), so
a write into a directory that doesn't exist is an error, not a side effect.

``flock`` is advisory and per open file description: two ``open()`` calls in the
same process contend like two processes do, which is what the tests rely on.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import calendar
import math
import os
import time
import tempfile
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from .paths import operation_path, validate_operation_id, validate_root, validate_scratch_label

DIR_MODE = 0o700
FILE_MODE = 0o600


def epoch_of(ts: str) -> float:
    """An envelope timestamp (UTC, ``…Z``) as epoch seconds: ``timegm``, never ``mktime``, so no local DST."""
    return calendar.timegm(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S"))


def env_number(env, name: str, default: float, *, minimum: float = 0.0) -> float:
    """A float setting from ``env``, never below ``minimum``.

    Unset, unparseable, negative or non-finite is the default: a typo must never
    become 0 (a retention cap of 0 days would retire everything at once).
    """
    try:
        value = float(env.get(name) or default)
    except ValueError:
        return default
    return max(value, minimum) if math.isfinite(value) and value >= 0 else default


def utc_seconds(epoch: float | None = None) -> str:
    """``epoch`` (default: now) as ``YYYY-MM-DDTHH:MM:SSZ``, UTC. The run records' and telemetry's timestamp."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if epoch is None else epoch))


def ensure_dir(path: Path) -> Path:
    """Create ``path`` and any missing parents, each ``0700``; return it.

    ``Path.mkdir(parents=True)`` applies ``mode`` to the leaf only, so missing
    ancestors are created one at a time. Directories that already exist are
    left untouched — never chmod something the store didn't create.
    """
    if path.is_dir():
        return path  # the common case: one stat, no ancestor walk
    missing = []
    probe = path
    while not probe.exists():
        missing.append(probe)
        probe = probe.parent
    for directory in reversed(missing):
        try:
            directory.mkdir(mode=DIR_MODE)
        except FileExistsError:
            pass  # created concurrently by another process
    return path


def make_scratch(parent: Path, label: str) -> Path:
    """Create a unique private scratch directory under ``parent``."""
    label = validate_scratch_label(label)
    ensure_dir(parent)
    return Path(tempfile.mkdtemp(prefix=f"{label}.", dir=parent))


class OperationAllocationError(OSError):
    """An operation allocation failed after identifying its exact directory."""

    def __init__(self, path: Path, cause: OSError):
        self.path = path
        super().__init__(f"operation allocation at {path} is incomplete: {cause}")


def allocate_operation(
    root: Path,
    *,
    label: str | None = None,
    operation_id: str | None = None,
) -> Path:
    """Exclusively allocate a standalone operation directory beneath ``root``.

    Exactly one form is accepted: a validated label asks for a generated ID,
    while an explicit ID is allocated exactly as supplied. Partial allocations
    are intentionally retained for inspection and are named in any error.
    """
    if (label is None) == (operation_id is None):
        raise ValueError("provide exactly one of label or operation_id")
    generated = operation_id is None
    if generated:
        label = validate_scratch_label(label)  # type: ignore[arg-type]
    else:
        operation_id = validate_operation_id(operation_id)  # type: ignore[arg-type]

    root = validate_root(Path(root))
    operations = root / "operations"
    ensure_dir(operations)
    while True:
        selected_id = f"op-{uuid.uuid4().hex}" if generated else operation_id
        allocation = operation_path(root, selected_id)  # type: ignore[arg-type]
        try:
            allocation.mkdir(mode=DIR_MODE)
            break
        except FileExistsError:
            if generated:
                continue
            raise FileExistsError(f"operation allocation already exists: {allocation}") from None
        except OSError as exc:
            raise OperationAllocationError(allocation, exc) from exc

    try:
        (allocation / "scratch").mkdir(mode=DIR_MODE)
        (allocation / "artifacts").mkdir(mode=DIR_MODE)
        atomic_write_json(
            allocation / "operation.json",
            {"version": 1, "operation_id": selected_id, "label": label if generated else None},
            durable=True,
        )
    except OSError as exc:
        raise OperationAllocationError(allocation, exc) from exc
    return allocation


def atomic_write_bytes(path: Path, data: bytes, *, durable: bool = False) -> None:
    """Write ``data`` to ``path`` atomically (temp file + ``os.replace``), mode ``0600``.

    Atomic for readers. Not crash-durable by default (no ``fsync``) — right for
    projections, which ``rebuild`` regenerates. ``durable=True`` fsyncs the file
    and its directory, for state no log can regenerate (``consumers.json``, an
    archived summary). ``path.parent`` must already exist.
    """
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            if durable:
                fh.flush()
                os.fsync(fh.fileno())
        os.chmod(tmp, FILE_MODE)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise
    if durable:
        dfd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)


def atomic_write_text(path: Path, text: str, *, durable: bool = False) -> None:
    """Write ``text`` as UTF-8 to ``path`` atomically (:func:`atomic_write_bytes`)."""
    atomic_write_bytes(path, text.encode("utf-8"), durable=durable)


def atomic_write_json(path: Path, obj: object, *, durable: bool = False) -> None:
    """Write ``obj`` as pretty JSON to ``path`` atomically (:func:`atomic_write_text`)."""
    atomic_write_text(path, json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n", durable=durable)


def read_json(path: Path) -> object | None:
    """Parse ``path`` as JSON; ``None`` if it is missing or unparseable."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
        return None


def file_size(path: Path | str | None) -> int:
    """A file's size in bytes; 0 if there is no path or no file."""
    try:
        return os.stat(path).st_size if path else 0
    except OSError:
        return 0


LOG_LIMIT = 1024 * 1024  #: a log past this size is rotated to ``<name>.old`` (one generation kept)


def rotated(path: Path) -> Path:
    """The one generation :func:`cap_log` keeps: ``<path>.old``."""
    return path.with_name(path.name + ".old")


def cap_log(path: Path, limit: int = LOG_LIMIT) -> Path:
    """Rotate ``path`` to ``<path>.old`` once it passes ``limit`` bytes; return ``path``.

    For the store's own diagnostic logs (hook errors, worker stderr), so a host
    where something fails on every hook can't grow them without bound.
    """
    try:
        if path.stat().st_size > limit:
            os.replace(path, rotated(path))
    except OSError:
        pass
    return path


def append_jsonl(path: Path, record: dict, *, durable: bool = True) -> None:
    """Append ``record`` as one line to ``path``: :func:`append_jsonl_many` with one record."""
    append_jsonl_many(path, [record], durable=durable)


def append_jsonl_many(path: Path, records: list[dict], *, durable: bool = True) -> None:
    """Append ``records`` as lines to ``path`` (created ``0600``) in one write; fsync once when ``durable``.

    One write, so a writer killed after it returns leaves every record or (a
    torn tail aside) none: the store uses it for events that must land together.

    If the file ends mid-line (a previous writer was killed), a newline is
    written first so the fragment stays one skippable line and ``record`` lands
    intact. Short writes are retried until the whole line is on disk. Callers
    that need ordering across several files (the store) serialize under their
    own lock; ``path.parent`` must already exist.

    ``durable=False`` skips the fsync: on slow storage it dominates an append
    (tens of ms on an SD card), and a caller whose records are derivable can
    trade a crash-lost line for that.
    """
    line = "".join(json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"
                   for record in records)
    fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, FILE_MODE)
    try:
        size = os.fstat(fd).st_size
        if size and os.pread(fd, 1, size - 1) != b"\n":
            line = "\n" + line
        view = memoryview(line.encode("utf-8"))
        while view:
            view = view[os.write(fd, view):]
        if durable:
            os.fsync(fd)
    finally:
        os.close(fd)


@dataclass(frozen=True)
class JsonlRead:
    """Result of reading a log: parsed records plus what was skipped."""

    records: list[dict]
    skipped: int
    bytes: int

    @property
    def lines(self) -> int:
        """Non-blank lines read: every one is either a record or a skip."""
        return len(self.records) + self.skipped


def read_jsonl(path: Path) -> JsonlRead:
    """Read every parseable object line from ``path``.

    Lines that are blank, not JSON, or not a JSON object are skipped and counted
    — a torn final line from a killed writer must not make a whole log unreadable.
    A missing file reads as empty.
    """
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return JsonlRead(records=[], skipped=0, bytes=0)
    records: list[dict] = []
    skipped = 0
    for chunk in raw.split(b"\n"):
        if not chunk.strip():
            continue
        try:
            obj = json.loads(chunk.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            skipped += 1
            continue
        if isinstance(obj, dict):
            records.append(obj)
        else:
            skipped += 1
    return JsonlRead(records=records, skipped=skipped, bytes=len(raw))


@contextlib.contextmanager
def exclusive_lock(path: Path, *, blocking: bool = True) -> Iterator[bool]:
    """Hold an exclusive ``flock`` on ``path`` for the ``with`` body; yield whether it was taken.

    Blocking by default (always ``True``). With ``blocking=False`` a lock
    someone else holds yields ``False`` at once — single-flight work (one
    summarizer per segment, one harvest per host) leaves it to the holder.
    The lock file's directory must already exist: taking a lock never creates
    directories.
    """
    fd = os.open(path, os.O_RDWR | os.O_CREAT, FILE_MODE)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        os.close(fd)
