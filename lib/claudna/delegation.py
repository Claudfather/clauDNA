"""Foreground native workers with shared consultations and exclusive edits per Git worktree."""
from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import selectors
import shutil
import signal
import stat
import subprocess
import tempfile
import time
import uuid
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from claudna.redact import redact_strings, redact_text
from claudna.session_store.events import AGENT_CLIS, SESSION_PROVIDERS
from claudna.session_store.fsio import atomic_write_json, ensure_dir, exclusive_lock, read_json
from claudna.session_store.paths import CHILD_ENV, GrokIdentityError, InvalidSessionId, grok_session_id, validate_sid
from claudna.session_store.project import load_lifecycle, session_facts
from claudna.session_store.store import (
    NotAppendable, SessionHandle, SessionStore, StoreError, captured_lifecycle, record_delegation,
)

RECORD_LIMIT, RESPONSE_LIMIT, TAIL_LIMIT = 1048576, 65536, 16384
PAYLOAD_LIMIT = 32768
SIMPLIFY_MODELS = {"claude": "sonnet", "codex": "gpt-6.2-sol"}
COORDINATION_VERSION = 1
REGISTRY_VERSION = 2
GIT_TIMEOUT_SECONDS = 10
OPERATOR_PREFIX = "Operator-verified termination: "
LAUNCHABLE = ("idle", "cleaned", "recovered")


class DelegationError(ValueError):
    """A request cannot be performed without guessing or widening authority."""


class ParentUnavailable(DelegationError):
    def __init__(self, message: str, reason: str, capture_state: str):
        super().__init__(message)
        self.reason = reason
        self.capture_state = capture_state


@dataclass
class Request:
    parent_sid: str
    parent_provider: str
    provider: str
    cwd: str
    owned_paths: list[str]
    task: str
    model: str | None = None
    deadline_seconds: float = 300
    workspace_owned: bool = False
    read_only: bool = False
    simplify: dict | None = None
    prepared: dict | None = None


@dataclass
class Result:
    job_id: str = ""
    outcome: str = "incomplete"
    child_sid: str | None = None
    exit_code: int | None = None
    summary: str = ""
    cleanup: str = "pending"
    permission_denials: list[dict] = field(default_factory=list)
    coordination: dict | None = None
    simplify: dict | None = None


def native_command(request: Request, session_id: str | None = None) -> list[str]:
    if request.provider not in AGENT_CLIS:
        raise DelegationError("unsupported native provider")
    binary = shutil.which(request.provider)
    if not binary:
        raise DelegationError(f"{request.provider} CLI is not installed")
    if request.provider == "codex":
        command = [binary, "exec", "--sandbox", "read-only" if request.read_only else "workspace-write", "--json"]
    else:
        stream = request.simplify is not None
        command = [binary, "--print", "--output-format", "stream-json" if stream else "json",
                   "--permission-prompts", "none"]
        if stream:
            command += ["--verbose", "--no-session-persistence"]
            if session_id:
                command += ["--session-id", session_id]
        if request.read_only:
            command += ["--tools", "Read,Glob,Grep"]
    if request.model:
        command += ["--model", request.model]
    if request.provider == "codex":
        command.append("-")
    elif request.simplify is not None:
        command.append("/simplify")
    return command


def worker_prompt(request: Request) -> str:
    """Text sent on stdin. Native /simplify takes its scope from the worktree."""
    if request.simplify is not None and request.provider == "claude":
        return ""
    limits = ("commits, pushes, deployments, external messages, detached processes or dependency installs. "
              "Preserve project policy and others' work. Report actual results; do not self-certify acceptance.")
    if request.simplify is not None:
        return ("Simplify the changes for clarity, reuse and efficiency without changing behavior. No subagents. "
                f"Review the local changes in this worktree. Edit only {json.dumps(request.owned_paths)}. "
                f"Leave edits unstaged. No {limits}\n{request.task}")
    return f"Bounded task. Own only: {', '.join(request.owned_paths)}. No subagents, {limits}\n{request.task}"


class NativeObservation:
    """Only explicit native evidence; final model prose is not an acceptance verdict."""

    def __init__(self, provider: str, simplify: bool = False):
        self.provider, self.sid, self.response = provider, None, ""
        self.completed = self.failed = self.invalid = False
        self.cancelled = False
        self.permission_denials = []
        self.simplify, self.model = simplify, None
        self.initial_model = None
        self.protocol_problem = ""

    def _claude_cleanup(self, record: dict) -> None:
        kind = record.get("type")
        if record.get("parent_tool_use_id") is not None or record.get("agent_id") is not None:
            if kind == "result":
                raise ValueError("unexpected nested native result")
            return
        if kind == "system" and record.get("subtype") == "init":
            model, commands = record.get("model"), record.get("slash_commands")
            if (not isinstance(model, str) or not model.startswith("claude-sonnet-")
                    or self.initial_model not in (None, model)):
                raise ValueError("expected Sonnet for native Simplify")
            if not isinstance(commands, list) or "simplify" not in commands:
                raise ValueError("native /simplify command unavailable")
            self.initial_model = model
            self.completed = False
        elif kind == "assistant":
            message = record.get("message")
            if not isinstance(message, dict) or not self.initial_model or message.get("model") != self.initial_model:
                raise ValueError("unexpected model")
            self.model = self.initial_model
            self.completed = False
        elif kind == "result" and not self.model:
            raise ValueError("missing Sonnet response")

    def read(self, line: bytes) -> None:
        try:
            record = json.loads(line)
            if not isinstance(record, dict):
                raise ValueError("protocol record must be an object")
            kind = record.get("type")
            sid = record.get("thread_id") if kind == "thread.started" else None
            if self.simplify:
                if self.provider == "claude":
                    sid = record.get("session_id")
                    if sid is None and kind in ("system", "assistant", "user", "result"):
                        raise ValueError("missing native simplification identity")
                    self._claude_cleanup(record)
                else:
                    if self.completed or self.failed:
                        raise ValueError("event after native result")
                    if kind == "thread.started" and (not sid or self.sid):
                        raise ValueError("invalid cleanup thread start")
                    if kind != "thread.started" and (not self.sid or record.get("thread_id", self.sid) != self.sid):
                        raise ValueError("missing or changed cleanup thread")
                    if "model" in record:
                        if record["model"] != SIMPLIFY_MODELS["codex"]:
                            raise ValueError("unexpected cleanup model")
                        self.model = record["model"]
            if self.provider == "claude" and kind == "result":
                sid = record.get("session_id")
                self.completed = record.get("subtype") == "success" and record.get("is_error") is False
                # Background work can produce several results in one Claude session.
                # Keep the final response without losing earlier failures or denials.
                self.failed = self.failed or not self.completed
                self.response = record.get("result", "")
                denials = record.get("permission_denials")
                if (not isinstance(denials, list) or any(not isinstance(d, dict) for d in denials)
                        or len(json.dumps(self.permission_denials + denials).encode()) > RESPONSE_LIMIT):
                    raise ValueError("invalid or oversized permission-denial metadata")
                if self.simplify:
                    # Keep prompts, arguments and private connector names out of diagnostics.
                    names = (d.get("tool_name", d.get("tool")) for d in denials)
                    known = ("Agent", "Bash", "Read", "Glob", "Grep", "Edit", "Write")
                    denials = [{"tool_name": name if name in known else "unknown tool"} for name in names]
                self.permission_denials.extend(redact_strings(denials))
            if self.provider == "codex":
                if kind == "turn.completed":
                    self.completed = True
                elif kind in ("error", "turn.failed"):
                    self.failed = True
                elif kind == "item.completed" and isinstance(record.get("item"), dict):
                    item = record["item"]
                    if item.get("type") == "agent_message":
                        self.response = item.get("text", "")
                    elif item.get("type") == "refusal":
                        self.failed = True
            if sid is not None:
                validate_sid(sid)
                if self.sid and self.sid != sid:
                    raise ValueError("native identity changed")
                self.sid = sid
            if not isinstance(self.response, str) or len(self.response.encode()) > RESPONSE_LIMIT:
                raise ValueError("native result exceeds response limit")
        except (ValueError, TypeError) as exc:
            if self.simplify and not self.protocol_problem:
                self.protocol_problem = ("invalid native session ID" if isinstance(exc, InvalidSessionId)
                                         else redact_text(str(exc))[:160])
            self.invalid, self.response = True, ""


def _git(cwd: str, *args: str, env: dict | None = None, stdin: bytes | None = None) -> str:
    try:
        # Snapshot/index writes and detached checkout creation must not
        # trigger repository hooks that regenerate files in the caller.
        result = subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=",
                                 "-c", "core.splitIndex=false", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd,
                                capture_output=True, input=stdin, timeout=GIT_TIMEOUT_SECONDS, env=env)
    except subprocess.TimeoutExpired as exc:
        raise DelegationError(f"git {args[0]} timed out after {GIT_TIMEOUT_SECONDS} seconds") from exc
    if result.returncode:
        if args[0] == "rev-parse":
            raise DelegationError("workspace must be an existing Git checkout with a committed baseline")
        detail = os.fsdecode(result.stderr).strip().partition("\n")[0] or f"exit code {result.returncode}"
        raise DelegationError(f"git {args[0]} failed: {redact_text(detail)}")
    # Git's -z paths can contain both CR and LF. Never translate line endings.
    return os.fsdecode(result.stdout).removesuffix("\n")


def _check_lifecycle_file(parent: SessionHandle) -> None:
    try:
        info = parent.paths.lifecycle.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISREG(info.st_mode):
        raise DelegationError("unsafe parent lifecycle file")


def _parent(store: SessionStore, sid: str, provider: str, *, finishing: bool = False):
    parent = store.session(sid)
    _check_lifecycle_file(parent)
    capture_state = parent.capture_state()
    if capture_state != "captured":
        raise ParentUnavailable("parent session is not recorded", "parent_not_captured", capture_state)
    facts = session_facts(load_lifecycle(parent.paths).events)
    if facts.status == "unknown" or facts.agent_cli != provider:
        raise ParentUnavailable("parent provider does not match recorded session",
                                "parent_provider_mismatch", capture_state)
    if provider == "codex" and facts.status == "closed" and not finishing:
        raise ParentUnavailable("Codex parent session is closed", "parent_closed", capture_state)
    return parent


def _grok_parent(store: SessionStore) -> SessionHandle:
    """Resolve the Agents Window conversation from the current shell, never from request JSON."""
    try:
        sid = grok_session_id()
    except GrokIdentityError as exc:
        raise ParentUnavailable(str(exc), exc.reason, "unknown") from exc
    parent = store.session(sid)
    if parent.paths.dir.is_symlink() or parent.paths.lock.is_symlink():
        raise DelegationError("unsafe parent session directory or lock")
    _check_lifecycle_file(parent)
    if parent.capture_state() in ("absent", "artifact-only"):
        return parent
    return _parent(store, sid, "grok-build")


def _worker_problem(provider: str) -> str | None:
    """Test only local CLI and login availability. Never persist account output or send a task."""
    binary = shutil.which(provider)
    if not binary:
        return "cli_missing"
    args = ["auth", "status"] if provider == "claude" else ["login", "status"]
    try:
        check = subprocess.run([binary, *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return "login_check_failed"
    return None if check.returncode == 0 else "login_unavailable"


def codex_preflight(store: SessionStore) -> dict:
    """Resolve the current Codex parent using only its native aliases and recorded lifecycle."""
    return preflight(store, "codex")


def _codex_ids() -> set[str]:
    """Either native alias can identify this shell. If both exist they must agree."""
    return {sid for name in ("CODEX_THREAD_ID", "CODEX_SESSION_ID") if (sid := os.environ.get(name))}


def _claude_ids() -> set[str]:
    return {sid for name in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID") if (sid := os.environ.get(name))}


def _grok_shell() -> bool:
    return os.environ.get("CURSOR_AGENT") == "1" and bool(os.environ.get("CURSOR_CONVERSATION_ID"))


def _codex_host_conflict() -> bool:
    return _grok_shell() or any(os.environ.get(name) for name in (
        "CLAUDE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "GROK_SESSION_ID"))


def preflight(store: SessionStore, host: str, provider: str | None = None, *, simplify: bool = False) -> dict:
    """Read-only readiness check. Grok's task-specific choice stays with the coordinator."""
    if (host not in SESSION_PROVIDERS or (host == "claude" and not simplify)
            or (provider is not None and (provider not in AGENT_CLIS or (host != "grok-build" and not simplify)))):
        raise DelegationError("unsupported preflight pairing")
    if os.environ.get("CLAUDNA_SESSION_STORE") == "0":
        return {"outcome": "blocked", "reason": "session_store_disabled"}
    if os.environ.get(CHILD_ENV) == "1":
        return {"outcome": "blocked", "reason": "delegated_child"}
    try:
        if host == "grok-build":
            sid = _grok_parent(store).sid
        else:
            if host == "claude":
                ids = _claude_ids()
                conflict = _codex_ids() or _grok_shell() or os.environ.get("GROK_SESSION_ID")
            else:
                ids, conflict = _codex_ids(), _codex_host_conflict()
            if not ids:
                return {"outcome": "blocked", "reason": "missing_native_identity"}
            if len(ids) != 1 or conflict:
                return {"outcome": "blocked", "reason": "conflicting_native_identity"}
            sid, = ids
            validate_sid(sid)
            _parent(store, sid, host)
    except InvalidSessionId:
        return {"outcome": "blocked", "reason": "invalid_native_identity"}
    except ParentUnavailable as exc:
        if exc.capture_state == "absent" and host == "codex":
            # Path.is_dir() can mask permission errors as absence on Python 3.14.
            try:
                store.session(sid).paths.dir.stat()
            except FileNotFoundError:
                pass
        return {"outcome": "blocked", "reason": exc.reason, "capture_state": exc.capture_state,
                "error": str(exc)}
    check = reconcile(store, dry_run=True)
    # Preflight has no workspace or access mode. Only run can check for overlap.
    if check["outcome"] not in LAUNCHABLE and check.get("scope") != "workspace":
        return {"outcome": "blocked", "reason": check.get("category", check["outcome"]),
                "coordination": check}
    ready = {"outcome": "ready", "parent_sid": sid, "parent_provider": host}
    if simplify:
        for candidate in ((provider,) if provider else SIMPLIFY_MODELS):
            if not _worker_problem(candidate):
                ready.update(provider=candidate, model=SIMPLIFY_MODELS[candidate])
                break
        else:
            return {"outcome": "blocked", "reason": "no_available_worker"}
    elif host == "grok-build":
        candidates = (provider,) if provider else AGENT_CLIS
        problems = {p: problem for p in candidates if (problem := _worker_problem(p))}
        ready["available"] = [p for p in candidates if p not in problems]
        ready["unavailable"] = problems
        if not ready["available"]:
            ready.update(outcome="blocked", reason="no_available_worker")
    elif not shutil.which("claude"):
        return {"outcome": "blocked", "reason": "claude_cli_missing"}
    if check.get("diagnostics"):
        ready["coordination"] = {"issues": len(check["diagnostics"]), "action": "See reconcile --dry-run"}
    if check.get("scope") == "workspace" and check["outcome"] == "needs_attention":
        ready["coordination"] = check
    return ready


def _coordinator(store: SessionStore, parent_sid: str, parent_provider: str) -> SessionHandle:
    if os.environ.get("CLAUDNA_SESSION_STORE") == "0":
        raise DelegationError("session logging is disabled")
    if os.environ.get(CHILD_ENV) == "1":
        raise DelegationError("recursive delegation is disabled")
    if parent_provider not in SESSION_PROVIDERS:
        raise DelegationError("unsupported provider")
    if parent_provider == "grok-build":
        parent = _grok_parent(store)
        if parent_sid != parent.sid:
            raise DelegationError("request does not match the native Grok Build conversation")
        return parent
    return _parent(store, parent_sid, parent_provider)


def _owned_cwd(cwd: str, workspace_owned: bool) -> str:
    if (workspace_owned is not True or not isinstance(cwd, str)
            or not Path(cwd).is_absolute() or not Path(cwd).is_dir()):
        raise DelegationError("explicit absolute owned-workspace handoff is required")
    return str(Path(cwd).resolve(strict=True))


def _validate(request: Request, store: SessionStore) -> SessionHandle:
    parent = _coordinator(store, request.parent_sid, request.parent_provider)
    if request.provider not in AGENT_CLIS:
        raise DelegationError("unsupported provider")
    if request.provider == request.parent_provider and request.simplify is None:
        raise DelegationError("use native subagents for same-provider work")
    if not isinstance(request.read_only, bool):
        raise DelegationError("explicit absolute owned-workspace handoff is required")
    if request.model is not None and (not isinstance(request.model, str) or not request.model.strip()):
        raise DelegationError("model must be an explicit name or null for the native default")
    if (isinstance(request.deadline_seconds, bool) or not isinstance(request.deadline_seconds, (int, float))
            or not math.isfinite(request.deadline_seconds) or not 1 <= request.deadline_seconds <= 3600):
        raise DelegationError("deadline must be between 1 and 3600 seconds")
    if not isinstance(request.task, str) or not request.task or len(request.task.encode()) > RESPONSE_LIMIT:
        raise DelegationError("task must be nonempty and at most 64 KiB")
    if (not isinstance(request.owned_paths, list) or not request.owned_paths
            or any(not isinstance(p, str) or not p or Path(p).is_absolute() or ".." in Path(p).parts
                   for p in request.owned_paths)):
        raise DelegationError("explicit workspace-relative owned paths are required")
    return parent


def _review_worktree(cwd: str) -> bool:
    return (_git(cwd, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD"
            and _git(cwd, "rev-parse", "--absolute-git-dir")
            != _git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"))


def _checked_index(cwd: str, operation: str) -> list[str]:
    entries = _git(cwd, "ls-files", "-v", "--stage", "-z").split("\0")[:-1]
    if any(not entry.startswith("H ") for entry in entries):
        raise DelegationError(f"{operation} requires a resolved, non-sparse index without assume-unchanged entries")
    return entries


def _review_changes(cwd: str) -> set[str]:
    _checked_index(cwd, "native simplification")
    # Without rename folding, both the source and destination must be owned.
    status = _git(cwd, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all", "--ignored")
    return {entry[3:] for entry in status.split("\0") if entry}


def _patch(cwd: str, *args: str) -> bytes:
    text = _git(cwd, "diff", "--no-ext-diff", "--no-textconv", "--no-color",
                "--src-prefix=a/", "--dst-prefix=b/", "--unified=3", *args)
    return os.fsencode(text + "\n") if text else b""


def _local_changes(request: Request) -> str:
    """Expose only the approved slice as ordinary, unstaged changes in a disposable checkout."""
    refs, cwd = request.simplify, request.cwd
    if request.prepared is None:
        raise DelegationError("native cleanup requires a disposable checkout from Delegate prepare")
    if request.provider == "claude":
        source = Path(request.prepared["source"])
        # Claude shares the primary checkout's local settings, but also reads
        # any worktree-specific settings in the directory it starts from.
        for name in ("settings.json", "settings.local.json"):
            if name == "settings.local.json" and source == _primary_worktree(str(source)):
                continue
            policy, prepared = source / ".claude" / name, Path(cwd) / ".claude" / name
            try:
                policy.lstat()
            except FileNotFoundError:
                continue
            if (policy.is_symlink() or not policy.is_file() or not prepared.is_file()
                    or policy.read_bytes() != prepared.read_bytes()):
                raise DelegationError(f"Claude cleanup cannot preserve .claude/{name} from the caller")
    patch = _patch(cwd, refs["base"] + "..." + refs["head"])
    # Move only this detached HEAD and index. -N keeps newly added files in plain git diff.
    _git(cwd, "reset", "--mixed", "-N", "--quiet", refs["base"])
    try:
        if not patch or _patch(cwd) != patch or _patch(cwd, "HEAD") != patch or _patch(cwd, refs["head"]):
            raise DelegationError("could not reproduce the exact local changes in the prepared checkout")
    except DelegationError:
        _git(cwd, "reset", "--mixed", "--quiet", refs["head"])
        raise
    return hashlib.sha256(patch).hexdigest()


def _cleanup_result(request: Request, digest: str, model: str | None) -> dict:
    """Return only the changes relative to the input snapshot. Never copy the checkout."""
    refs, cwd = request.simplify, request.cwd
    if not _review_worktree(cwd) or _git(cwd, "rev-parse", "HEAD") != refs["base"]:
        raise DelegationError("workspace revision changed")
    owned = set(request.owned_paths)
    _checked_index(cwd, "cleanup")
    # Never copy ignored build products, or discard edits a worker staged separately.
    status = _git(cwd, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all", "--ignored")
    ignored = 0
    for entry in status.split("\0")[:-1]:
        if entry.startswith("!!") and entry[3:] not in owned:
            ignored += 1
        elif entry[0] != " " or entry[3:] not in owned:
            raise DelegationError("workspace exceeded assigned scope or contains staged edits")
    paths = _git(cwd, "diff", "--name-only", "-z", "--no-renames", refs["head"], "--").split("\0")[:-1]
    if not set(paths) <= owned:
        raise DelegationError("workspace exceeded owned paths")
    edits = _patch(cwd, "--binary", refs["head"], "--")
    restored = _git(cwd, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=A", refs["head"], "--")
    # Leave the parent an ordinary diff containing just the worker's changes.
    _git(cwd, "reset", "--mixed", "--quiet", refs["head"])
    if restored:
        # A restored deletion would otherwise disappear from the diff as untracked.
        # These exact owned paths were tracked at the base even if now ignored.
        _git(cwd, "--literal-pathspecs", "add", "-f", "-N", "--", *restored.split("\0")[:-1])
    if _patch(cwd, "--binary") != edits:
        raise DelegationError("workspace changed during cleanup handoff")
    return {**refs, "procedure": "claude_simplify" if request.provider == "claude" else "codex_cleanup",
            "requested_model": request.model, **({"model": model} if model else {}),
            "diff_sha256": digest, "changed_paths": paths, "edits_sha256": hashlib.sha256(edits).hexdigest(),
            "ignored_files": ignored}


def _baseline(request: Request) -> str:
    base = _git(request.cwd, "rev-parse", "HEAD")
    if request.simplify is not None:
        refs = request.simplify
        if (request.model != SIMPLIFY_MODELS[request.provider] or request.read_only
                or not isinstance(refs, dict) or set(refs) != {"base", "head"} or refs["head"] != base
                or not isinstance(refs["base"], str) or len(refs["base"]) != len(base)
                or not re.fullmatch("[0-9a-f]+", refs["base"])):
            raise DelegationError("native cleanup requires its designated model and pinned base and current head")
        _check_git_environment()
        if (not _review_worktree(request.cwd) or _git(request.cwd, "rev-parse", "--show-prefix")
                or _git(request.cwd, "merge-base", refs["base"], base) != refs["base"]):
            raise DelegationError("native simplification requires a detached linked worktree and pinned merge base")
        paths = _git(request.cwd, "diff", "--name-only", "-z", "--no-renames", refs["base"] + "..." + base)
        if not paths or set(paths.rstrip("\0").split("\0")) != set(request.owned_paths):
            raise DelegationError("native simplification requires ownership of the exact nonempty diff")
        if _review_changes(request.cwd):
            raise DelegationError("native simplification requires a clean worktree including ignored files")
    elif not request.read_only and _git(request.cwd, "status", "--porcelain", "--untracked-files=all"):
        raise DelegationError("editing requires a clean owned workspace")
    return base


def _workspace(cwd: str) -> dict:
    """Subdirectories and aliases belong to the checkout, not the shared Git common dir."""
    root = Path(_git(cwd, "rev-parse", "--show-toplevel")).resolve(strict=True)
    if not Path(cwd).is_relative_to(root):
        raise DelegationError("workspace is outside the Git worktree")
    info = root.stat()
    return {"root": str(root), "device": info.st_dev, "inode": info.st_ino}


def _overlaps(left: dict, right: dict) -> bool:
    a, b = Path(left["root"]), Path(right["root"])
    return (a.is_relative_to(b) or b.is_relative_to(a)
            or (left["device"], left["inode"]) == (right["device"], right["inode"]))


def _check_git_environment() -> None:
    # These override both Git's cwd discovery and the worker's write destination.
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY"):
        if key in os.environ:
            raise DelegationError(f"cannot isolate a worktree with {key} set")


def _checkpoint(source: str, untracked_paths: list[str]) -> tuple[str, str]:
    """Materialize working versions without inheriting the caller's cached stat data."""
    head = _git(source, "rev-parse", "HEAD")
    index = Path(_git(source, "rev-parse", "--absolute-git-dir")) / "index"
    original = index.read_bytes()
    entries = _checked_index(source, "checkpoint")
    if not isinstance(untracked_paths, list) or not all(isinstance(p, str) and p for p in untracked_paths):
        raise DelegationError("untracked_paths must list exact non-ignored files")
    if untracked_paths:
        untracked = set(_git(source, "ls-files", "--others", "--exclude-standard", "-z").split("\0"))
        if any(p not in untracked or p.endswith("/") for p in untracked_paths):
            raise DelegationError("select only exact, non-ignored untracked files at the caller root")
    with tempfile.TemporaryDirectory(prefix="delegate-index-") as tmp:
        private = Path(tmp) / "index"
        env = dict(os.environ, GIT_INDEX_FILE=str(private), GIT_LITERAL_PATHSPECS="1")
        # A newer index timestamp can make a same-size, same-mtime edit look clean.
        records = "".join(entry[2:] + "\0" for entry in entries)
        _git(source, "update-index", "-z", "--index-info", env=env, stdin=os.fsencode(records))
        _git(source, "add", "-u", env=env)
        if untracked_paths:
            # Unlike add, update-index never traverses a replacement directory.
            names = os.fsencode("\0".join(untracked_paths) + "\0")
            try:
                _git(source, "update-index", "--add", "-z", "--stdin", env=env, stdin=names)
            except DelegationError as exc:
                raise DelegationError(f"could not stage exact untracked files: {exc}") from exc
            tracked = {entry.partition("\t")[2] for entry in entries}
            captured = _git(source, "ls-files", "--stage", "-z", env=env).split("\0")[:-1]
            modes = {e.partition("\t")[2]: e[:6] for e in captured}
            additions = {path: modes[path] for path in modes.keys() - tracked}
            if (additions.keys() != set(untracked_paths)
                    or not set(additions.values()) <= {"100644", "100755", "120000"}):
                raise DelegationError("untracked file selection changed during checkpoint")
        tree = _git(source, "write-tree", env=env)
        if (head != _git(source, "rev-parse", "HEAD") or original != index.read_bytes()
                or _git(source, "diff", "--name-only", "--ignore-submodules=none", env=env)):
            raise DelegationError("caller changed during checkpoint or has dirty submodules")
    if tree == _git(source, "rev-parse", head + "^{tree}"):
        return head, head
    # No branch, stash, reset or commit on the caller's branch. This object is
    # reachable through the detached worktrees only, never an integration patch.
    base = _git(source, "-c", "user.name=clauDNA", "-c", "user.email=delegate@localhost",
                "commit-tree", tree, "-p", head, "-m", "Private Delegate working snapshot")
    return head, base


def _primary_worktree(source: str) -> Path:
    # A linked checkout may already be under <main>-worktrees.
    listing = _git(source, "worktree", "list", "--porcelain", "-z")
    return Path(listing.partition("\0")[0].removeprefix("worktree "))


def _worktree_parent(source: str) -> Path:
    primary = _primary_worktree(source)
    directory = primary.with_name(primary.name + "-worktrees")
    if not directory.is_absolute() or directory.is_symlink() or directory.resolve().is_relative_to(Path(source)):
        raise DelegationError("unsafe sibling worktree directory")
    return directory


def prepare(store: SessionStore, *, parent_sid: str, parent_provider: str, cwd: str, workspace_owned: bool,
            count: int, untracked_paths: list[str], _created: list[str] | None = None) -> dict:
    """Pin once for this group. The parent can resume work after preparation."""
    _check_shell(parent_sid, parent_provider)
    _coordinator(store, parent_sid, parent_provider)
    _check_git_environment()
    if type(count) is not int or count < 1:
        raise DelegationError("prepare requires a positive editor count")
    caller = _workspace(_owned_cwd(cwd, workspace_owned))
    if caller != _workspace(os.getcwd()):
        raise DelegationError("prepare must run from the calling checkout")
    source = caller["root"]
    root = _coordination_root(store)
    with _coordination_lock(root / ".lock") as taken:
        if not taken:
            raise DelegationError("coordination is busy")
        claims = []
        prior = _reconcile_locked(store, root / "active.json", dry_run=True, claims=claims)
        if prior["outcome"] not in LAUNCHABLE:
            raise DelegationError(prior["reason"])
        if any(claim.conflicts(caller, True) for claim in claims):
            raise DelegationError("caller has an active editor or unresolved worker")
        directory = _worktree_parent(source).resolve()
        # Only ancestors matter here. Sibling checkouts below the container
        # are independent and may already have running editors.
        if (any(directory.is_relative_to(claim.state["workspace"]["root"]) for claim in claims)
                or any((p / ".git").exists() for p in (directory, *directory.parents))):
            raise DelegationError("worktree destination is inside another checkout or protected workspace")
        head, base = _checkpoint(source, untracked_paths)

    directory.mkdir(mode=0o700, exist_ok=True)
    worktrees = []
    created = [] if _created is None else _created
    for _ in range(count):
        # Defer cancellation only for the allocation and receipt update.
        previous = signal.pthread_sigmask(signal.SIG_BLOCK, (signal.SIGINT, signal.SIGTERM, signal.SIGHUP))
        try:
            target = tempfile.mkdtemp(prefix="delegate-", dir=str(directory))
            created.append(target)
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, previous)
        _git(source, "worktree", "add", "--detach", target, base)
        worktrees.append({**_workspace(target), "base": base, "source": source, "parent_sid": parent_sid})
    return {"outcome": "prepared", "head": head, "base": base, "worktrees": worktrees}


def _prepared_cwd(request: Request, cwd: str) -> str:
    _check_git_environment()
    receipt = request.prepared
    if request.read_only or not isinstance(receipt, dict):
        raise DelegationError("prepared worktrees require an editable workspace")
    source = _workspace(cwd)["root"]
    target = _owned_cwd(receipt["root"], True)
    if (target == source or Path(target).parent != _worktree_parent(source)
            or not Path(target).name.startswith("delegate-")
            or receipt != {**_workspace(target), "base": receipt["base"], "source": source,
                           "parent_sid": request.parent_sid}
            or _git(target, "rev-parse", "--abbrev-ref", "HEAD") != "HEAD"
            or _git(source, "rev-parse", "--path-format=absolute", "--git-common-dir")
            != _git(target, "rev-parse", "--path-format=absolute", "--git-common-dir")):
        raise DelegationError("prepared worktree does not match the caller and original checkout")
    return target


@dataclass
class _Claim:
    state: dict
    live: bool

    def conflicts(self, workspace: dict, read_only: bool) -> bool:
        if self.live and self.state["read_only"] and read_only:
            return False
        return _overlaps(workspace, self.state["workspace"])

    def problem(self) -> dict:
        if not self.live:
            return {**_problem("unresolved_worker", "Worker exit was not observed. Do not relaunch.", self.state),
                    "scope": "workspace"}
        return {"outcome": "busy", "category": "workspace_conflict", "scope": "workspace",
                "job_id": self.state["job_id"], "parent_sid": self.state["parent_sid"],
                "read_only": self.state["read_only"], "reason": "An active delegation needs this worktree.",
                "action": "Wait for the conflicting job or use an independent worktree."}


def _launcher_live(path: Path, read_only: bool) -> bool:
    """Probe the launcher's lock on its immutable running payload. Never infer exit from absence."""
    with path.open("rb") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if read_only:
                # A damaged access flag cannot downgrade a live editor into a reader.
                fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return True
    return False


def _data(state: dict, *, cleanup: str = "pending", summary: str = "") -> dict:
    return {"provider": state["provider"], "child_sid": state.get("child_sid"),
            **({"simplify": True} if state.get("simplify") else {}),
            "exit_code": state.get("exit_code"), "outcome": state["outcome"],
            "cleanup": cleanup, "summary": summary,
            **({"permission_denials": state["permission_denials"]} if "permission_denials" in state else {})}


def _save_payload(path: Path, state: dict) -> None:
    if len(json.dumps(state).encode()) > PAYLOAD_LIMIT:
        raise DelegationError("operational record exceeds 32 KiB")
    atomic_write_json(path, state, durable=True)


def _pointer(state: dict) -> dict:
    return {"version": COORDINATION_VERSION, "job_id": state["job_id"],
            "parent_sid": state["parent_sid"], "parent_provider": state["parent_provider"]}


def _matches_pointer(pointer: object, state: dict) -> bool:
    if not isinstance(pointer, dict) or not isinstance(state, dict):
        return False
    try:
        return pointer == _pointer(state)
    except (KeyError, TypeError, ValueError):
        return False


def _pointers(path: Path) -> list[dict]:
    """Read the whole index under .lock. Never treat a damaged index as empty."""
    try:
        index = _read_record(path, limit=RECORD_LIMIT)
    except FileNotFoundError:
        return []
    if index.get("version") != REGISTRY_VERSION:
        if path.stat().st_size > PAYLOAD_LIMIT:
            raise DelegationError("oversized legacy pointer")
        return [index]  # Legacy full record or single v1 pointer.
    jobs = index.get("jobs")
    if (type(index["version"]) is not int or set(index) != {"version", "jobs"}
            or not isinstance(jobs, list) or not jobs):
        raise DelegationError("invalid active job index")
    seen = set()
    for pointer in jobs:
        if (not isinstance(pointer, dict) or set(pointer) != {"version", "job_id", "parent_sid", "parent_provider"}
                or type(pointer["version"]) is not int or pointer["version"] != COORDINATION_VERSION
                or validate_sid(pointer["job_id"]) in seen or pointer["parent_provider"] not in SESSION_PROVIDERS):
            raise DelegationError("invalid or duplicate active job")
        validate_sid(pointer["parent_sid"])
        seen.add(pointer["job_id"])
    return jobs


def _registry(jobs: list[dict]) -> dict:
    index = {"version": REGISTRY_VERSION, "jobs": jobs}
    if len(json.dumps(index, indent=2).encode()) + 1 > RECORD_LIMIT:
        raise DelegationError("active job index exceeds 1 MiB")
    return index


def _clear_pointer(path: Path, expected: dict) -> bool:
    jobs = _pointers(path)
    if expected not in jobs:
        return False
    jobs.remove(expected)
    if jobs:
        atomic_write_json(path, _registry(jobs), durable=True)
    else:
        path.unlink()
    return True


def _save_pointer(path: Path, index: dict) -> None:
    atomic_write_json(path, index, durable=True)


def _terminal(state: dict) -> bool:
    if not isinstance(state, dict) or state.get("phase") != "finished" or "recovery_evidence" in state:
        return False
    outcome = state.get("outcome")
    code = state.get("exit_code")
    if code is None:  # _observe could not start the process.
        return outcome == "failed" and state.get("child_sid") is None
    return (type(code) is int and (outcome in ("failed", "timeout", "cancelled", "protocol_error")
                                   or (outcome == "completed" and code == 0)))


def _operator_recovered(state: dict) -> bool:
    """The old exact-job operator receipt (9620b3d) is never a native finish."""
    evidence = state.get("recovery_evidence")
    error = state.get("observation_error", "")
    if not (state["phase"] == "recovered" and state["coordination_cleared"]
            and isinstance(evidence, str) and evidence.strip() and len(OPERATOR_PREFIX + evidence) <= 1000
            and redact_text(evidence) == evidence and isinstance(error, str) and len(error) <= 1000
            and redact_text(error) == error):
        return False
    if state["exit_code"] is None:
        return state["outcome"] == "incomplete" and state["child_sid"] is None
    # The old launcher could reap the child yet fail to cancel its process group.
    return bool(error) and state["outcome"] in ("failed", "timeout", "cancelled", "protocol_error")


def _valid_payload(store: SessionStore, state: dict) -> bool:
    if not isinstance(state, dict):
        return False
    required = {"version", "job_id", "parent_sid", "parent_provider", "provider", "cwd", "base",
                "phase", "outcome", "child_sid", "exit_code", "coordination_cleared"}
    allowed = required | {"permission_denials"}
    if state.get("version") == REGISTRY_VERSION:
        allowed = required | {"read_only", "workspace"}
        workspace = state.get("workspace")
        if (state.get("phase") != "running" or state.get("outcome") != "incomplete"
                or state.get("child_sid") is not None or state.get("exit_code") is not None
                or state.get("coordination_cleared") is not False or type(state.get("read_only")) is not bool
                or not isinstance(workspace, dict) or set(workspace) != {"root", "device", "inode"}
                or not isinstance(workspace["root"], str) or not Path(workspace["root"]).is_absolute()
                or type(workspace["device"]) is not int or type(workspace["inode"]) is not int
                or not isinstance(state.get("cwd"), str) or not Path(state["cwd"]).is_relative_to(workspace["root"])):
            return False
    if state.get("simplify") is True and not state.get("read_only"):
        allowed.add("simplify")
    if state.get("phase") == "recovered":
        allowed.update(("recovery_evidence", "observation_error"))
    if not required <= state.keys() <= allowed:
        return False
    if (type(state["version"]) is not int or state["version"] not in (1, REGISTRY_VERSION)
            or not isinstance(state["job_id"], str) or not isinstance(state["parent_sid"], str)
            or not isinstance(state["parent_provider"], str) or state["parent_provider"] not in SESSION_PROVIDERS
            or not isinstance(state["provider"], str) or state["provider"] not in AGENT_CLIS
            or (state["parent_provider"] == state["provider"] and not state.get("simplify"))
            or not isinstance(state["cwd"], str) or not Path(state["cwd"]).is_absolute()
            or not isinstance(state["base"], str) or len(state["base"]) not in (40, 64)
            or any(char not in "0123456789abcdef" for char in state["base"])
            or type(state.get("permission_denials", 0)) is not int or state.get("permission_denials", 0) < 0
            or not isinstance(state["phase"], str) or not isinstance(state["outcome"], str)
            or (state["child_sid"] is not None and not isinstance(state["child_sid"], str))
            or (state["exit_code"] is not None and type(state["exit_code"]) is not int)
            or type(state["coordination_cleared"]) is not bool):
        return False
    try:
        validate_sid(state["parent_sid"])
        if state["child_sid"] is not None:
            validate_sid(state["child_sid"])
        store.session(state["parent_sid"]).paths.delegation_record(state["job_id"])
    except (ValueError, TypeError):
        return False
    return True


def _valid_legacy_record(store: SessionStore, state: dict) -> bool:
    """The pre-pointer format stored the whole job in active.json."""
    if state.keys() & {"version", "coordination_cleared", "recovery_evidence", "observation_error"}:
        return False
    if not _valid_payload(store, {**state, "version": 1, "coordination_cleared": False}):
        return False
    try:
        uuid.UUID(state["job_id"])
    except ValueError:
        return False
    return len(state["job_id"]) <= 64 and len(state["base"]) == 40 and len(state["cwd"]) <= 4096


def _receipt_suffix(state: dict) -> str:
    """Older launchers reject unknown terminal formats in their own receipt files."""
    if state.get("simplify"):
        return ".simplify"
    return ".receipt" if state["parent_provider"] == "grok-build" else ".json"


def _retain_receipt(path: Path, suffix: str) -> None:
    """Change the suffix only after verified pointer release."""
    receipt = path.with_suffix(suffix)
    if receipt == path:
        return
    if receipt.exists() or receipt.is_symlink():
        raise DelegationError("conflicting delegation receipt")
    path.rename(receipt)


def _finalize(store: SessionStore, pointer_path: Path, payload_path: Path | None, state: dict) -> str:
    """Release only a matching terminal job. Legacy jobs have no separate retry payload."""
    if not _terminal(state):
        raise DelegationError("worker exit was not observed; do not clean or relaunch")
    expected = _pointer(state) if payload_path else state
    if expected not in _pointers(pointer_path):
        raise DelegationError("active delegation pointer changed before cleanup")
    parent = store.session(state["parent_sid"])
    captured = parent.capture_state() not in ("absent", "artifact-only")
    if captured:
        parent = _parent(store, state["parent_sid"], state["parent_provider"], finishing=True)
        if state.get("child_sid"):
            parent.link_child(state["child_sid"], relation="delegation", child_agent_cli=state["provider"],
                              job_id=state["job_id"], parent_agent_cli=state["parent_provider"])
        record_delegation(parent, state["job_id"], "finished", _data(state))
    if payload_path:
        state["coordination_cleared"] = True
        _save_payload(payload_path, state)
    elif captured:
        # The legacy active record must survive until both events are durable.
        record_delegation(parent, state["job_id"], "cleaned", _data(state, cleanup="complete"))
    if not _clear_pointer(pointer_path, expected):
        raise DelegationError("active delegation pointer changed during cleanup")
    if payload_path:
        _retain_receipt(payload_path, _receipt_suffix(state))
    if captured and payload_path:
        record_delegation(parent, state["job_id"], "cleaned", _data(state, cleanup="complete"))
    return "" if captured else "Parent history is absent. Released the terminal job without recreating history."


def _problem(category: str, reason: str, state: dict | None = None, *, pending: bool = False) -> dict:
    result = {"outcome": "cleanup_pending" if pending else "needs_attention",
              "category": category, "reason": reason,
              "action": ("Retry reconcile under the same lock." if pending else
                         "Preserve records and edits. Verify worker termination and ownership before retrying.")}
    for key in ("parent_sid", "job_id"):
        try:
            result[key] = validate_sid((state or {}).get(key))
        except InvalidSessionId:
            pass
    return result


def _read_record(path: Path, *, limit: int = PAYLOAD_LIMIT) -> dict:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        raise DelegationError("unsafe operational record")
    record = read_json(path)
    if not isinstance(record, dict):
        raise DelegationError("invalid operational record")
    return record


def _history(parent: SessionHandle) -> tuple[str | None, dict]:
    """Index each parent's log once, even for many jobs or a partially restored store."""
    _check_lifecycle_file(parent)
    log = load_lifecycle(parent.paths)
    if not captured_lifecycle(log):
        if not log.events and parent.capture_state() in ("absent", "artifact-only"):
            return None, {}
        raise DelegationError("invalid lifecycle")
    jobs = {}
    for event in log.events:
        data = event["data"]
        if event["kind"] in ("delegation.updated", "session.child_linked") and "job_id" in data:
            jobs.setdefault(data["job_id"], []).append(data)
    return session_facts(log.events).agent_cli, jobs


def _phases(state: dict, history: tuple) -> set:
    """Absence is different from contradictory evidence, including links and decisions."""
    provider, jobs = history
    if provider is not None and provider != state["parent_provider"]:
        raise DelegationError("parent provider mismatch")
    phases = set()
    recovered = state["phase"] == "recovered"
    for data in jobs.get(state["job_id"], ()):
        phase = data.get("phase", "link")
        if phase in phases or (phase in ("accepted", "rejected") and phases & {"accepted", "rejected"}):
            raise DelegationError("duplicate transition")
        phases.add(phase)
        if phase == "link":
            expected = {"relation": "delegation", "child_sid": state["child_sid"],
                        "child_agent_cli": state["provider"]}
        elif phase == "started":
            expected = {**_data({"provider": state["provider"], "outcome": "incomplete",
                                 "simplify": state.get("simplify")}), "phase": phase}
        else:
            if recovered and phase in ("finished", "accepted"):
                raise DelegationError("operator recovery cannot imply native completion")
            expected = _data(state, cleanup="complete" if phase == "cleaned" else "pending",
                             summary=OPERATOR_PREFIX + state["recovery_evidence"] if recovered else "")
            expected["phase"] = phase
            if phase in ("accepted", "rejected"):
                # A decision has independent evidence and may predate cleanup.
                expected.update(summary=data["summary"], cleanup=data["cleanup"])
        if data != {**expected, "job_id": state["job_id"]}:
            raise DelegationError("contradictory transition")
    return phases


def _recover_cleared_payloads(store: SessionStore, *, dry_run: bool, active: dict, histories: dict) -> dict:
    """A missing pointer cannot rule out an orphan. Validate all jobs before writing."""
    pending, diagnostics, receipts = [], [], []
    seen = set()
    for sid in store.session_ids():
        parent = store.session(sid)
        directory = parent.paths.delegation
        try:
            if directory.is_symlink() or parent.paths.dir.is_symlink():
                raise DelegationError("unsafe directory")
            paths = sorted(p for p in directory.iterdir() if p.suffix in (".json", ".receipt", ".simplify"))
        except FileNotFoundError:
            continue
        except (OSError, DelegationError):
            return _problem("unsafe_directory", "Cannot inspect session delegation records.", {"parent_sid": sid})
        history = histories.get(sid)
        for path in paths:
            identity = {"parent_sid": sid, "job_id": path.stem}
            if path.stem in seen:
                return _problem("ownership_conflict", "Job has multiple owners.", identity)
            seen.add(path.stem)
            if path.stem in active:
                owner = active[path.stem]
                if "version" not in owner or sid != owner["parent_sid"] or path.suffix != ".json":
                    return _problem("ownership_conflict", "Active job has multiple owners.", identity)
                continue  # Already checked against the active pointer.
            try:
                state = _read_record(path)
                if not _valid_payload(store, state) or any(state[k] != v for k, v in identity.items()):
                    raise DelegationError("invalid payload")
            except (OSError, ValueError, RecursionError):
                return _problem("invalid_payload", "Unsafe, unreadable or mismatched job payload.", identity)
            if not state["coordination_cleared"] or not (_terminal(state) or _operator_recovered(state)):
                return _problem("unresolved_worker", "Worker exit or coordination release is unverified.", identity)
            suffix = _receipt_suffix(state)
            if path.suffix not in (".json", suffix):
                return _problem("invalid_payload", "Unexpected delegation receipt format.", identity)
            try:
                if history is None:
                    history = _history(parent)
                phases = _phases(state, history)
            except (OSError, ValueError, StoreError):
                return _problem("history_conflict", "Check parent lifecycle, provider and job evidence.", identity)
            if path.suffix != suffix:
                if dry_run:
                    diagnostics.append({**identity, "category": "receipt_pending",
                                        "action": "Run reconcile to finish retaining the delegation receipt."})
                else:
                    receipts.append((path, suffix))
            if state["phase"] == "recovered":
                interrupted = "cleanup_pending" in phases and "cleaned" not in phases
                diagnostics.append({**identity,
                                    "category": "operator_cleanup_pending" if interrupted else "operator_recovered",
                                    "action": "Retain the original operator receipt. No native finish inferred."})
            elif "finished" not in phases:
                # A retired or restored log may have *none* of this job. Do not
                # manufacture an observed finish, a parent decision or a child link.
                diagnostics.append({**identity, "category": "missing_finished",
                                    "action": "Keep the terminal payload. No lifecycle replay without a finish."})
            elif "cleaned" not in phases:
                if dry_run:
                    diagnostics.append({**identity, "category": "missing_cleaned",
                                        "action": "Run reconcile to append the matching cleanup."})
                else:
                    pending.append((parent, state))
    for path, suffix in receipts:
        try:
            _retain_receipt(path, suffix)
        except OSError:
            diagnostics.append({"job_id": path.stem, "category": "receipt_pending",
                                "action": "Check directory write access and retry reconcile."})
    recovered = []
    for parent, state in pending:
        try:
            record_delegation(parent, state["job_id"], "cleaned", _data(state, cleanup="complete"))
        except OSError:
            # The slot was already released. A read-only archive need not
            # block another launch, but a damaged or changed log still must.
            try:
                phases = _phases(state, _history(parent))
            except (OSError, ValueError, StoreError):
                return _problem("history_conflict", "Cannot verify history after cleanup.", state)
            if "cleaned" not in phases:
                diagnostics.append({"parent_sid": parent.sid, "job_id": state["job_id"],
                                    "category": "cleanup_write",
                                    "action": "Check history write access and retry reconcile."})
                continue
        except (ValueError, StoreError):
            return _problem("history_conflict", "Parent lifecycle changed during cleanup.", state)
        recovered.append(state["job_id"])
    result = {"outcome": "recovered", "job_ids": recovered} if recovered else {"outcome": "idle"}
    if diagnostics:
        result["diagnostics"] = diagnostics
    return result


def _finish_pointer(store: SessionStore, pointer_path: Path, pointer: dict, payload_path: Path | None,
                    state: dict, phases: set) -> dict:
    missing_finish = state.get("coordination_cleared") and "finished" not in phases
    try:
        if state.get("coordination_cleared"):
            # Never replay a link or a finish into a possibly restored log.
            if not _clear_pointer(pointer_path, pointer):
                raise DelegationError("active delegation pointer changed during cleanup")
            if payload_path:
                _retain_receipt(payload_path, _receipt_suffix(state))
            if "finished" in phases and "cleaned" not in phases:
                record_delegation(store.session(state["parent_sid"]), state["job_id"], "cleaned",
                                  _data(state, cleanup="complete"))
            warning = "Released the terminal pointer without recreating history." if missing_finish else ""
        else:
            warning = _finalize(store, pointer_path, payload_path, state)
    except OSError:
        return _problem("cleanup_write", "Could not finish active cleanup.", state, pending=True)
    except (ValueError, KeyError, StoreError):
        return _problem("history_conflict", "Check active pointer and parent lifecycle.", state)
    return {"outcome": "cleaned", "job_id": state["job_id"], **({"warning": warning} if warning else {})}


def _active_payload(store: SessionStore, pointer: dict) -> tuple[Path | None, dict]:
    if "version" not in pointer:
        if not _valid_legacy_record(store, pointer):
            raise DelegationError("invalid legacy record")
        return None, pointer
    paths = store.session(pointer["parent_sid"]).paths
    path = paths.delegation_record(pointer["job_id"])
    if paths.dir.is_symlink() or paths.delegation.is_symlink():
        raise DelegationError("unsafe directory")
    state = _read_record(path)
    if (type(pointer["version"]) is not int or not _valid_payload(store, state)
            or not _matches_pointer(pointer, state)):
        raise DelegationError("invalid pointer")
    return path, state


def _reconcile_locked(store: SessionStore, pointer_path: Path, *, dry_run: bool = False,
                      claims: list[_Claim] | None = None) -> dict:
    """Validate every owner before any replay. A running job protects only its own worktree."""
    try:
        pointers = _pointers(pointer_path)
    except (OSError, ValueError, RecursionError):
        return _problem("invalid_pointer", "Cannot read the active delegation index safely.")
    active, histories, terminal, running = {}, {}, [], []
    for pointer in pointers:
        try:
            path, state = _active_payload(store, pointer)
        except (OSError, ValueError, KeyError, RecursionError):
            return _problem("invalid_pointer", "Check active pointer and matching durable payload.", pointer)
        active[state["job_id"]] = state
        if path and _operator_recovered(state):
            return {**_problem("operator_cleanup_pending", "Operator recovery stopped before pointer removal.", state),
                    "action": "Preserve the pointer. Retry the original operator recovery with the identical receipt."}
        if state.get("version") != REGISTRY_VERSION and not _terminal(state):
            return _problem("unresolved_worker", "Worker exit was not observed. Do not relaunch.", state)
        sid = state["parent_sid"]
        try:
            if sid not in histories:
                histories[sid] = _history(store.session(sid))
            phases = _phases(state, histories[sid])
            if state.get("version") == REGISTRY_VERSION:
                if phases != {"started"}:
                    raise DelegationError("running job lacks a unique start")
                running.append(_Claim(state, _launcher_live(path, state["read_only"])))
            else:
                terminal.append((pointer, path, state, phases))
        except (OSError, ValueError, StoreError):
            return _problem("history_conflict", "Check parent lifecycle, provider and job evidence.", state)

    report = _recover_cleared_payloads(store, active=active, histories=histories, dry_run=dry_run)
    if report["outcome"] not in LAUNCHABLE:
        return report
    for pointer, path, state, phases in terminal:
        if state.get("coordination_cleared") and "finished" not in phases:
            report.setdefault("diagnostics", []).append({
                "category": "missing_finished", "job_id": state["job_id"], "parent_sid": state["parent_sid"],
                "action": "Release only the matching pointer. Preserve the gap in history."})
        if dry_run:
            report.setdefault("diagnostics", []).append({
                "category": "terminal_pointer", "job_id": state["job_id"], "parent_sid": state["parent_sid"],
                "action": "Run reconcile to finalize the terminal job and release its pointer."})
            continue
        result = _finish_pointer(store, pointer_path, pointer, path, state, phases)
        if result["outcome"] != "cleaned":
            return result
        report.update(result)
        if len(terminal) > 1:
            report.setdefault("job_ids", []).append(result["job_id"])
    if terminal and not dry_run and report.get("diagnostics"):
        # SessionStart forwards the active-cleanup report into the next briefing.
        report["issues"] = len(report.pop("diagnostics"))
        report["action"] = "See reconcile --dry-run"
    if claims is not None:
        claims.extend(running)
    elif running:
        for claim in running:
            if not claim.live:
                return {**report, **claim.problem()}
        # General inspection cannot identify a conflict without a proposed worktree.
        if report["outcome"] == "idle":
            report.update(outcome="busy", scope="workspace")
        report["active_count"] = len(running)
    return report


@contextmanager
def _coordination_lock(path: Path, *, finishing: bool = False, opportunistic: bool = False):
    """Serialize index updates, distinguishing them from a legacy worker holding .lock.

    New launchers queue on the stable directory inode before taking the old lock.
    A legacy worker can therefore still return busy immediately. Neither lock is
    held during worker execution. A finishing job must persist its observed exit.
    """
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | (fcntl.LOCK_NB if opportunistic else 0))
        except BlockingIOError:
            yield False
            return
        with exclusive_lock(path, blocking=finishing) as taken:
            yield taken
    finally:
        os.close(directory)


def reconcile(store: SessionStore, *, dry_run: bool = False) -> dict:
    root = store.root / "delegation"
    lock = root / ".lock"
    if root.is_symlink() or lock.is_symlink():
        return _problem("unsafe_lock", "Check the delegation directory and lock.")
    if not root.exists() or (dry_run and not lock.exists()):
        # Snapshot before first use. Never create coordination state for inspection.
        report = _reconcile_locked(store, root / "active.json", dry_run=True)
        if lock.exists():
            return {"outcome": "busy"}
        if not dry_run and any(d["category"] in ("missing_cleaned", "receipt_pending")
                               for d in report.get("diagnostics", ())):
            ensure_dir(root)
        else:
            return report
    # SessionStart runs ordinary reconciliation on the briefing's time budget.
    # Preflight (dry run) can wait for a consistent snapshot during simultaneous admissions.
    with _coordination_lock(lock, opportunistic=not dry_run) as taken:
        return _reconcile_locked(store, root / "active.json", dry_run=dry_run) if taken else {"outcome": "busy"}


def _observe(command: list[str], request: Request) -> tuple[int | None, NativeObservation, bool, str]:
    observation = NativeObservation(request.provider, request.simplify is not None)
    timed_out, tail, buffer, dropping = False, b"", b"", False
    deadline = time.monotonic() + request.deadline_seconds
    try:
        env = {**os.environ, CHILD_ENV: "1"}
        prompt = worker_prompt(request).encode()
        process = subprocess.Popen(command, cwd=request.cwd, env=env,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   start_new_session=True)
    except (OSError, ValueError) as exc:
        return None, observation, False, redact_text(str(exc))
    # Popen.__exit__ waits indefinitely even when group cancellation failed.
    # Own the pipes separately so an unverified worker can be reported.
    with process.stdin, process.stdout, process.stderr:
        try:
            with selectors.DefaultSelector() as selector:
                for stream, events in ((process.stdin, selectors.EVENT_WRITE),
                                       (process.stdout, selectors.EVENT_READ), (process.stderr, selectors.EVENT_READ)):
                    os.set_blocking(stream.fileno(), False)
                    selector.register(stream, events)
                while selector.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        timed_out = True
                        break
                    for key, _ in selector.select(min(remaining, 1)):
                        stream = key.fileobj
                        if stream is process.stdin:
                            try:
                                count = os.write(stream.fileno(), prompt[:65536])
                                prompt = prompt[count:]
                            except BrokenPipeError:
                                prompt = b""
                            if not prompt:
                                selector.unregister(stream)
                                stream.close()
                            continue
                        chunk = os.read(stream.fileno(), 65536)
                        if not chunk:
                            selector.unregister(stream)
                            continue
                        if stream is process.stderr:
                            tail = (tail + chunk)[-TAIL_LIMIT:]
                            continue
                        for part in chunk.splitlines(keepends=True):
                            ended = part.endswith(b"\n")
                            if not dropping:
                                buffer += part
                                if len(buffer) > RECORD_LIMIT:
                                    observation.invalid, dropping, buffer = True, True, b""
                                    if observation.simplify and not observation.protocol_problem:
                                        observation.protocol_problem = "native event exceeds the size limit"
                            if ended:
                                if not dropping and buffer.strip():
                                    observation.read(buffer)
                                buffer, dropping = b"", False
                if buffer.strip() and not timed_out:
                    observation.read(buffer)
            if timed_out:
                raise subprocess.TimeoutExpired(command, request.deadline_seconds)
            exit_code = process.wait(timeout=max(0.01, deadline - time.monotonic()))
        except BaseException as exc:
            # A leader that exited may still have helpers holding the pipes.
            # Don't reap it with poll() before cancelling its owned group.
            try:
                if process.returncode is None:
                    os.killpg(process.pid, signal.SIGKILL)
            finally:
                exit_code = process.wait(timeout=1)
            if isinstance(exc, subprocess.TimeoutExpired):
                timed_out = True
            elif isinstance(exc, KeyboardInterrupt):
                observation.cancelled = True
            elif isinstance(exc, Exception):
                observation.failed, observation.response = True, ""
                tail = ("Observation failed: " + str(exc)).encode()[-TAIL_LIMIT:]
            else:
                raise
    return exit_code, observation, timed_out, redact_text(tail.decode(errors="replace"))


def _check_shell(parent_sid: str, parent_provider: str, *, simplify: bool = False) -> None:
    if _grok_shell() and parent_provider != "grok-build":
        raise DelegationError("a Grok Build agent must use its own conversation")
    codex_parent = parent_provider == "codex"
    expected = {parent_sid} if codex_parent else set()
    if _codex_ids() != expected or (codex_parent and _codex_host_conflict()):
        raise DelegationError("request does not match the current Codex identity")
    if parent_provider == "claude":
        ids = _claude_ids()
        if (simplify or ids) and (ids != {parent_sid} or os.environ.get("GROK_SESSION_ID")):
            raise DelegationError("request does not match the current Claude identity")


def _coordination_root(store: SessionStore) -> Path:
    root = ensure_dir(store.root / "delegation")
    if root.is_symlink() or (root / ".lock").is_symlink():
        raise DelegationError("unsafe delegation directory or lock")
    return root


def run_job(request: Request, store: SessionStore) -> Result:
    # Check shell identity before recovery can change history. A matching caller
    # can still finish pending cleanup when launching new jobs is disabled.
    _check_shell(request.parent_sid, request.parent_provider, simplify=request.simplify is not None)
    root = _coordination_root(store)
    path = root / "active.json"
    with ExitStack() as owner:
        with _coordination_lock(root / ".lock") as taken:
            if not taken:
                return Result(outcome="busy")
            claims = []
            prior = _reconcile_locked(store, path, claims=claims)
            if prior["outcome"] not in LAUNCHABLE:
                return Result(outcome=prior["outcome"], summary=prior["reason"], coordination=prior)
            parent = _validate(request, store)
            cwd = _owned_cwd(request.cwd, request.workspace_owned)
            if request.prepared is not None:
                cwd = _prepared_cwd(request, cwd)
            request = replace(request, cwd=cwd)
            workspace = _workspace(request.cwd)
            for claim in claims:
                if claim.conflicts(workspace, request.read_only):
                    conflict = claim.problem()
                    return Result(outcome=conflict["outcome"], summary=conflict["reason"], coordination=conflict)
            base = _baseline(request)
            if request.prepared is not None and request.prepared["base"] != base:
                raise DelegationError("prepared worktree changed its checkpoint")
            # A nested headless Claude can otherwise inherit its parent's session.
            session_id = str(uuid.uuid4()) if request.parent_provider == request.provider == "claude" else None
            command = native_command(request, session_id) if session_id else native_command(request)
            if request.parent_provider == "grok-build":
                problem = _worker_problem(request.provider)
                if problem:
                    raise DelegationError(f"{request.provider}: {problem}")
                parent.bind_grok_coordinator(os.getcwd())
            digest = _local_changes(request) if request.simplify is not None else None
            job_id = str(uuid.uuid4())
            state = {"version": 1, "job_id": job_id, "parent_sid": request.parent_sid,
                     "parent_provider": request.parent_provider,
                     "provider": request.provider, "cwd": request.cwd, "base": base,
                     "phase": "running", "outcome": "incomplete", "child_sid": None, "exit_code": None,
                     "coordination_cleared": False}
            if digest:
                state["simplify"] = True
            running = {**state, "version": REGISTRY_VERSION, "workspace": workspace, "read_only": request.read_only}
            payload_path = parent.paths.delegation_record(job_id)
            ensure_dir(payload_path.parent)
            index = _registry([*_pointers(path), _pointer(state)])
            _save_payload(payload_path, running)
            handle = owner.enter_context(payload_path.open("rb"))
            fcntl.flock(handle, fcntl.LOCK_SH if request.read_only else fcntl.LOCK_EX)
            try:
                record_delegation(parent, job_id, "started", _data(state))
            except NotAppendable:
                # SessionEnd won admission. No pointer or worker exists yet.
                payload_path.unlink()
                raise
            _save_pointer(path, index)

        # Only the job's own payload stays locked across native execution.
        try:
            exit_code, observed, timed_out, diagnostic = _observe(command, request)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            # An unsuccessful group cancellation or wait leaves the durable
            # running state and pointer authoritative.
            issue = _problem("unresolved_worker", "Could not verify worker group termination.", state)
            return Result(job_id, summary=issue["reason"], cleanup="needs_attention", coordination=issue)
        receipt = None
        if digest:
            if session_id and observed.sid and observed.sid != session_id:
                observed.sid = None
                observed.invalid = True
                observed.protocol_problem = "unexpected Claude cleanup session"
            elif request.provider == request.parent_provider and observed.sid == request.parent_sid:
                observed.sid = None
                observed.invalid = True
                observed.protocol_problem = "cleanup worker reused its parent identity"
            if (not observed.invalid and not observed.permission_denials and observed.completed
                    and not observed.failed and exit_code == 0 and not timed_out and not observed.cancelled):
                try:
                    receipt = _cleanup_result(request, digest, observed.model)
                except (ValueError, OSError):
                    observed.protocol_problem = "workspace changed revision or exceeded owned paths"
            if not receipt:
                if observed.protocol_problem:
                    reason = observed.protocol_problem
                elif observed.cancelled or timed_out:
                    reason = "worker cancelled" if observed.cancelled else "worker timed out"
                elif observed.permission_denials:
                    reason = "permission denied"
                elif observed.failed:
                    reason = "worker reported failure"
                elif exit_code is None:
                    reason = "worker could not start"
                else:
                    reason = f"worker exited {exit_code}" if exit_code else "missing completion"
                observed.failed = True
                observed.response = f"Cleanup unverified ({reason}). Inspect the existing job and prepared worktree."
        state.update(exit_code=exit_code, child_sid=observed.sid, phase="finished",
                     permission_denials=len(observed.permission_denials))
        state["outcome"] = ("cancelled" if observed.cancelled else "timeout" if timed_out else
                            "protocol_error" if observed.invalid else
                            "completed" if exit_code == 0 and observed.sid and observed.completed
                            and not observed.failed else "failed")
        result = Result(job_id, state["outcome"], observed.sid, exit_code,
                        redact_text(observed.response or diagnostic)[:RESPONSE_LIMIT],
                        permission_denials=observed.permission_denials)
        if result.outcome == "completed":
            result.simplify = receipt
        with _coordination_lock(root / ".lock", finishing=True):
            if _read_record(payload_path) != running:
                issue = _problem("invalid_payload", "Running record changed before cleanup.", state)
                result.coordination, result.cleanup = issue, "needs_attention"
                return result
            # Atomic replacement releases the running claim under the index lock.
            # Keep terminal records readable by the single-job launcher.
            _save_payload(payload_path, state)
            return _complete(store, parent, path, payload_path, state, result)


def _complete(store: SessionStore, parent: SessionHandle, path: Path, payload_path: Path,
              state: dict, result: Result) -> Result:
    job_id = state["job_id"]
    try:
        warning = _finalize(store, path, payload_path, state)
        result.cleanup = "complete"
        if warning:
            result.summary = (warning + "\n" + result.summary)[:RESPONSE_LIMIT]
    except OSError:
        # A projection refresh can fail after the cleaned event was fsynced.
        # Once marked cleared, finished already records pending cleanup.
        if not state["coordination_cleared"]:
            try:
                record_delegation(parent, job_id, "cleanup_pending", _data(state))
            except (OSError, ValueError, StoreError):
                pass  # The durable terminal payload remains the retry authority.
        result.cleanup = "pending"
    except (ValueError, StoreError) as exc:
        result.cleanup = "needs_attention"
        result.summary = (redact_text(str(exc)) + "\n" + result.summary)[:RESPONSE_LIMIT]
    return result


def settle(store: SessionStore, parent_sid: str, job_id: str, decision: str, evidence: str) -> dict:
    if decision not in ("accepted", "rejected") or not isinstance(evidence, str) or not evidence.strip():
        raise DelegationError("settlement requires an explicit decision and check evidence")
    parent = store.session(parent_sid)
    events = [e["data"] for e in load_lifecycle(parent.paths).events
              if e["kind"] == "delegation.updated" and e["data"]["job_id"] == job_id]
    finished = next((e for e in events if e["phase"] == "finished"), None)
    if not finished:
        raise DelegationError("job has no observed finish")
    return record_delegation(parent, job_id, decision, {
        **{k: v for k, v in finished.items() if k not in ("job_id", "phase")},
        "cleanup": "complete" if any(e["phase"] == "cleaned" for e in events) else "pending",
        "summary": evidence,
    })


def main(argv: list[str] | None = None) -> int:
    import argparse
    from claudna.session_store import readers

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("verb", choices=("preflight", "prepare", "run", "settle", "status", "reconcile"))
    parser.add_argument("--root")
    parser.add_argument("--request", choices=("-",))
    parser.add_argument("--parent")
    parser.add_argument("--host", choices=SESSION_PROVIDERS)
    parser.add_argument("--provider", choices=AGENT_CLIS, help="Restrict worker selection before submission")
    parser.add_argument("--simplify", action="store_true", help="Select a cleanup worker in preflight")
    parser.add_argument("--dry-run", action="store_true", help="Inspect reconciliation without changing state")
    args = parser.parse_args(argv)
    import sys

    try:
        if args.simplify and args.verb != "preflight":
            raise DelegationError("--simplify requires preflight")
        if args.provider and not args.simplify and (args.verb != "preflight" or args.host != "grok-build"):
            raise DelegationError("--provider requires preflight --host grok-build")
        if args.host and args.verb not in ("preflight", "status"):
            raise DelegationError("--host requires preflight or status")
        if args.dry_run and args.verb != "reconcile":
            raise DelegationError("--dry-run requires reconcile")
        store = SessionStore(Path(args.root)) if args.root else SessionStore()
        payload = None
        if args.request == "-":
            if args.verb not in ("prepare", "run", "settle"):
                raise DelegationError("JSON input is supported only by prepare, run and settle")
            raw = sys.stdin.buffer.read(RECORD_LIMIT + 1)
            if len(raw) > RECORD_LIMIT:
                raise DelegationError("request exceeds 1 MiB")
            payload = json.loads(raw)
        if args.verb == "preflight":
            if args.parent is not None:
                raise DelegationError("preflight uses the current native identity; omit --parent")
            output = preflight(store, args.host or "codex", args.provider, simplify=args.simplify)
        elif args.verb in ("prepare", "run"):
            if args.request != "-":
                raise DelegationError(f"{args.verb} requires --request -")
            handlers = {sig: signal.signal(sig, signal.default_int_handler) for sig in (signal.SIGTERM, signal.SIGHUP)}
            try:
                if args.verb == "prepare":
                    created = []
                    handlers[signal.SIGINT] = signal.getsignal(signal.SIGINT)
                    try:
                        try:
                            receipt = json.dumps(prepare(store, _created=created, **payload))
                            code = 0
                        finally:
                            # Both success and failure publish exactly one receipt.
                            for sig in handlers:
                                signal.signal(sig, signal.SIG_IGN)
                    except (ValueError, OSError, KeyboardInterrupt) as exc:
                        receipt = json.dumps({"outcome": "blocked", "retained_paths": created,
                                              "error": redact_text(str(exc) or "interrupted")[:1000]})
                        code = 1
                    print(receipt, flush=True)
                    return code
                if "native_simplify" in payload:
                    raise DelegationError("native_simplify changed. Use prepare and simplify with Claude and Sonnet.")
                output = asdict(run_job(Request(**payload), store))
                if output["coordination"] is None:
                    del output["coordination"]
                if output["simplify"] is None:
                    del output["simplify"]
            finally:
                for sig, handler in handlers.items():
                    signal.signal(sig, handler)
        elif args.verb == "settle":
            if args.request != "-":
                raise DelegationError("settle requires --request -")
            output = settle(store, **payload)
        elif args.verb == "status":
            if args.host:
                if args.host != "grok-build" or args.parent is not None:
                    raise DelegationError("use status --host grok-build or status --parent <sid>")
                args.parent = _grok_parent(store).sid
            if not args.parent:
                raise DelegationError("status requires --parent")
            if args.host and store.session(args.parent).capture_state() in ("absent", "artifact-only"):
                jobs = []
            else:
                jobs = readers.show(store, args.parent)["delegations"]
            output = {"delegations": jobs,
                      "active": read_json(store.root / "delegation" / "active.json")}
        else:
            output = reconcile(store, dry_run=args.dry_run)
        print(json.dumps(output))
        if args.verb == "preflight":
            return 0 if output["outcome"] == "ready" else 1
        return 0 if args.verb != "run" or (output["outcome"] == "completed" and output["cleanup"] == "complete") else 1
    except (OSError, ValueError, TypeError, KeyError, StoreError) as exc:
        output = {"outcome": "blocked", "error": redact_text(str(exc))[:1000]}
        if args.verb == "preflight":
            output["reason"] = "preflight_error"
        elif args.verb == "settle" and isinstance(exc, PermissionError):
            # A projection refresh can fail after the decision has been fsynced.
            output["reason"] = "settlement_permission_denied"
            output["action"] = ("Check status --parent for this job's decision and evidence. "
                                "If absent after a store write denial, request native review of "
                                "the same settle command only. Do not relaunch the worker.")
        print(json.dumps(output))
        return 1
