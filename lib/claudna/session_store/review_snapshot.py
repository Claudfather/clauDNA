"""Capture exact tracked local review inputs without writing Git objects."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import stat
import subprocess
from pathlib import Path

from .events import ARTIFACT_PROVIDERS

BYTE_LIMIT = 32 * 1024 * 1024
SCAN_LIMIT = 256 * 1024 * 1024
PATH_LIMIT = 50_000
RECEIPT_DEPTH_LIMIT = 64


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def require_sha256(expected: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("expected SHA-256 must be 64 lowercase hex digits")


def _git(repo: Path, *args: str, input_bytes: bytes | None = None) -> bytes:
    # Caller Git overrides must not silently select another index, repository or object store.
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
    try:
        result = subprocess.run(
            ["git", "--no-pager", "--no-replace-objects", "-c", "core.fsmonitor=false", "-C", str(repo), *args],
            capture_output=True, input=input_bytes, env=env, check=False, timeout=30,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"git {args[0]} timed out") from exc
    if result.returncode:
        raise ValueError(f"git {args[0]} failed ({result.returncode})")
    if len(result.stdout) > BYTE_LIMIT:
        raise ValueError("Git inventory exceeds the review snapshot limit")
    return result.stdout


def _rows(data: bytes, *, index: bool) -> dict:
    entries = {}
    for row in data.rstrip(b"\0").split(b"\0") if data else ():
        metadata, path = row.split(b"\t", 1)
        fields = metadata.split()
        mode, oid = (fields[0], fields[1]) if index else (fields[0], fields[2])
        if mode not in (b"100644", b"100755", b"120000") or (index and fields[2] != b"0"):
            raise ValueError("submodules, sparse trees and unmerged entries are unsupported")
        if path in entries or any(part in (b"", b".", b"..", b".git") for part in path.split(b"/")):
            raise ValueError("unsupported tracked path")
        entries[path] = (mode.decode("ascii"), oid.decode("ascii"))
    return entries


def _worktree_bytes(root_fd: int, path: bytes):
    """Read beneath open directory descriptors without traversing symlink parents."""
    parent_fd = os.dup(root_fd)
    try:
        *parents, name = path.split(b"/")
        for component in parents:
            child_fd = os.open(component, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
            os.close(parent_fd)
            parent_fd = child_fd
        info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        if stat.S_ISLNK(info.st_mode):
            return "120000", os.readlink(name, dir_fd=parent_fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("tracked path has an unsupported working-tree file type")
        reader = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
        with os.fdopen(reader, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > BYTE_LIMIT:
                raise ValueError("tracked working-tree file exceeds the snapshot limit or changed type")
            data = stream.read(BYTE_LIMIT + 1)
            if len(data) > BYTE_LIMIT:
                raise ValueError("tracked working-tree file exceeds the snapshot limit")
            return ("100755" if info.st_mode & stat.S_IXUSR else "100644"), data
    except FileNotFoundError:
        return None, None
    finally:
        os.close(parent_fd)


def _snapshot(repo: Path, base: str, algorithm: str) -> bytes:
    if _git(repo, "ls-files", "--others", "--exclude-standard", "-z"):
        raise ValueError("nonignored untracked files are outside the tracked review snapshot")
    head = _git(repo, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    index = _rows(_git(repo, "ls-files", "--stage", "-z"), index=True)
    for visibility in ("--ita-visible-in-index", "--ita-invisible-in-index"):
        data = _git(repo, "diff", "--cached", "--raw", "-z", "--no-renames", "--no-ext-diff",
                    "--no-textconv", visibility, head)
        if visibility == "--ita-visible-in-index":
            visible = data
        elif data != visible:
            raise ValueError("intent-to-add entries are unsupported")
    if any(entry[:2] != b"H " for entry in _git(repo, "ls-files", "-v", "-z").split(b"\0") if entry):
        raise ValueError("skip-worktree or assume-unchanged entries are unsupported")
    tree = {oid: _rows(_git(repo, "ls-tree", "-r", "-z", oid), index=False) for oid in (base, head)}
    tracked = tree[base].keys() | tree[head].keys() | index.keys()
    if len(tracked) > PATH_LIMIT:
        raise ValueError("tracked path count exceeds the review snapshot limit")
    object_ids = sorted({oid for inventory in (*tree.values(), index) for _, oid in inventory.values()})
    blob_types = _git(repo, "cat-file", "--batch-check=%(objecttype)",
                      input_bytes="".join(f"{oid}\n" for oid in object_ids).encode("ascii"))
    if blob_types.splitlines() != [b"blob"] * len(object_ids):
        raise ValueError("one or more immutable review objects are unavailable")
    paths = []
    size = 0
    scanned = 0
    root_fd = os.open(repo, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for path in sorted(tracked):
            indexed = index.get(path)
            worktree = None
            if indexed:
                mode, data = _worktree_bytes(root_fd, path)
                if data is not None:
                    scanned += len(data)
                    if scanned > SCAN_LIMIT:
                        raise ValueError("working-tree bytes scanned exceed the review snapshot limit")
                    blob = hashlib.new(algorithm, b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
                    worktree = {"mode": mode, "blob": blob}
                    if blob != indexed[1]:
                        size += len(data)
                        if size > BYTE_LIMIT:
                            raise ValueError("working-tree changes exceed the review snapshot limit")
                        worktree["base64"] = base64.b64encode(data).decode("ascii")
            paths.append({"path_base64": base64.b64encode(path).decode("ascii"),
                          "base": tree[base].get(path), "head": tree[head].get(path),
                          "index": indexed, "worktree": worktree})
    finally:
        os.close(root_fd)
    result = json.dumps({"format": 1, "object_format": algorithm, "base": base, "head": head,
                         "paths": paths}, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    if len(result) > BYTE_LIMIT:
        raise ValueError("serialized review snapshot exceeds the review snapshot limit")
    return result


def capture(repo: Path, base: str) -> bytes:
    """Include immutable Git object references and the exact changed worktree bytes."""
    if not repo.is_absolute():
        raise ValueError("worktree must be an absolute repository root")
    repo = repo.resolve(strict=True)
    top = Path(os.fsdecode(_git(repo, "rev-parse", "--show-toplevel").removesuffix(b"\n"))).resolve()
    if top != repo:
        raise ValueError("worktree must select the repository root")
    algorithm = _git(repo, "rev-parse", "--show-object-format").decode().strip()
    lengths = {"sha1": 40, "sha256": 64}
    if algorithm not in lengths or not re.fullmatch(r"[0-9a-f]{%d}" % lengths[algorithm], base):
        raise ValueError("comparison base must be a full commit ID in the repository's object format")
    if _git(repo, "rev-parse", "--verify", f"{base}^{{commit}}").decode().strip() != base:
        raise ValueError("comparison base must identify the exact commit")
    config = _git(repo, "config", "--null", "--list").split(b"\0")
    if any(key == b"extensions.partialclone" or (key.startswith(b"remote.") and key.endswith(b".promisor"))
           for key, _, _ in (entry.partition(b"\n") for entry in config)):
        raise ValueError("partial or promisor repositories are unsupported for reusable review")
    first = _snapshot(repo, base, algorithm)
    if _snapshot(repo, base, algorithm) != first:
        raise ValueError("tracked review inputs changed during capture")
    return first


def read_verified(root: Path, relative: Path, expected: str) -> bytes:
    """Return exactly the bytes verified, after the caller checks owner and scope."""
    require_sha256(expected)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("selected evidence path must remain inside the store")
    root_fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        mode, data = _worktree_bytes(root_fd, os.fsencode(relative))
    finally:
        os.close(root_fd)
    if mode not in ("100644", "100755") or data is None:
        raise ValueError("selected evidence is unavailable or is not a regular file")
    if sha256(data) != expected:
        raise ValueError("selected evidence differs from its expected SHA-256")
    return data


def _unique_receipt_keys(pairs: list[tuple[str, object]]) -> dict:
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError("parent acceptance repeats a JSON key")
        values[key] = value
    return values


def _reject_receipt_constant(value: str) -> None:
    raise ValueError(f"parent acceptance contains nonstandard JSON constant {value}")


def receipt_matches(data: bytes, expected: str, *, snapshot: str, plan: str, wait: str, base: str) -> None:
    """Check bindings; the parent, using real host controls, must establish provenance."""
    for digest in (expected, snapshot, plan, wait):
        require_sha256(digest)
    if len(data) > BYTE_LIMIT or sha256(data) != expected:
        raise ValueError("parent acceptance bytes differ from their expected SHA-256")
    try:
        receipt = json.loads(data, object_pairs_hook=_unique_receipt_keys,
                             parse_constant=_reject_receipt_constant)
    except RecursionError as exc:
        raise ValueError("parent acceptance JSON is nested too deeply") from exc
    sentinel = object()
    pending = [(iter((receipt,)), 0)]
    while pending:
        values, depth = pending[-1]
        value = next(values, sentinel)
        if value is sentinel:
            pending.pop()
        elif isinstance(value, (dict, list)):
            if depth >= RECEIPT_DEPTH_LIMIT:
                raise ValueError("parent acceptance JSON is nested too deeply")
            pending.append((iter(value.values() if isinstance(value, dict) else value), depth + 1))
    if not isinstance(receipt, dict) or type(receipt.get("format")) is not int or receipt["format"] != 1:
        raise ValueError("unsupported parent acceptance record")
    if (receipt.get("snapshot_sha256"), receipt.get("plan_sha256"), receipt.get("base")) != (snapshot, plan, base):
        raise ValueError("parent acceptance refers to different review inputs")
    if (receipt.get("verdict") != "accepted"
            or receipt.get("host") not in ARTIFACT_PROVIDERS
            or not isinstance(receipt.get("spawn_id"), str) or not receipt["spawn_id"]
            or receipt["spawn_id"] != receipt.get("completed_wait_id")
            or receipt.get("reviewer_snapshot_sha256") != snapshot
            or receipt.get("reviewer_plan_sha256") != plan
            or not isinstance(receipt.get("findings"), list)
            or not isinstance(receipt.get("verification_limits"), list)):
        raise ValueError("parent acceptance lacks a matching completed independent review")
    if receipt.get("completed_wait_sha256") != wait:
        raise ValueError("parent acceptance refers to different completed wait bytes")
    if not isinstance(receipt.get("role_sha256"), str):
        raise ValueError("parent acceptance lacks role SHA-256")
    require_sha256(receipt["role_sha256"])
