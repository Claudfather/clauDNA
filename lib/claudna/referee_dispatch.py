"""Restricted synthetic Claude candidate. No registered host inspector or public launch route.

The isolated candidate driver supplies a trusted host observer, never a worker
request, model assertion or environment switch. Ordinary Delegate stays closed.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Protocol, Union

from . import delegation as delegate
from .redact import redact_strings, redact_text
from .referee import (
    AdjudicationPacket, AdjudicationSubject, ConvergencePacket, ConvergenceSubject, decode_reply, validate_reply,
)
from .session_store.continuity import selected_artifact
from .session_store.fsio import atomic_write_text, ensure_dir, exclusive_lock
from .session_store.paths import CHILD_ENV, operation_path
from .session_store.project import load_lifecycle, session_facts
from .session_store.review_snapshot import read_verified, require_sha256, sha256
from .session_store.store import SessionStore, owned_session

Packet = Union[AdjudicationPacket, ConvergencePacket]
_SCOPE = "runtime:referee-synthetic"
_INPUTS = Path(__file__).resolve().parents[2] / "skills/review-work"
_ROUTES = {"adjudicate": ("fable", "high"), "convergence": ("sonnet", "medium")}
_FLAGS = (
    "--print", "--verbose", "--no-session-persistence", "--tools", "", "--strict-mcp-config",
    "--disable-slash-commands", "--no-chrome", "--permission-prompts", "none", "--include-hook-events",
    "--input-format", "stream-json", "--replay-user-messages", "--output-format", "stream-json",
)


class Unsupported(ValueError):
    """Missing authority, isolation or recovery evidence. Never resubmit an uncertain job."""


def _require(ok, reason="referee candidate evidence unavailable"):
    if not ok:
        raise Unsupported(reason)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def _safe(raw: bytes, obj):
    text = raw.decode()
    _require(redact_text(text) == text and redact_strings(obj) == obj, "unsafe referee data")


def _packet_ids(obj, mode):
    """Reject extra context even before matching the independently approved packet digest."""
    subject = AdjudicationSubject if mode == "adjudicate" else ConvergenceSubject
    groups = {"advisories", "verified_closures", "observed_regressions"} if mode == "convergence" else set()
    _require(obj.keys() == {"mode", "evidence"} | groups | {field.name for field in fields(subject)})

    def identifiers(group, names, prefix):
        rows = obj[group]
        _require(isinstance(rows, list) and all(isinstance(row, dict) and row.keys() == names for row in rows))
        ids = tuple(row["id"] for row in rows)
        _require(all(isinstance(key, str) and re.fullmatch(prefix + r"[1-9][0-9]{0,10}", key) for key in ids)
                 and len(set(ids)) == len(ids))
        return ids

    evidence = identifiers("evidence", {"id", "excerpt"}, "E")
    _require(evidence)
    if mode == "adjudicate":
        return evidence
    history = {"id", "impact", "evidence_ids"}
    for group in ("verified_closures", "observed_regressions"):
        identifiers(group, history, "F")
    slate = identifiers("advisories", history | {"proposed_fix", "change_surface", "verification_burden"}, "F")
    _require(slate)
    return slate


def _render(packet):
    _require(type(packet) in (AdjudicationPacket, ConvergencePacket))
    _require(type(packet.payload) is bytes and 0 < len(packet.payload) <= delegate.RESPONSE_LIMIT
             and sha256(packet.payload) == packet.digest, "invalid packet pin")
    obj = decode_reply(packet.payload.decode())
    _safe(packet.payload, obj)
    mode = "adjudicate" if isinstance(packet, AdjudicationPacket) else "convergence"
    _require(obj.get("mode") == mode and _json(obj) == packet.payload, "noncanonical packet")
    ids = _packet_ids(obj, mode)
    role = (_INPUTS / "referee.md").read_bytes()
    rubric = b""
    text = b"## Referee\n" + role
    if mode == "adjudicate":
        rubric = (_INPUTS / "severity-categories.md").read_bytes()
        _require(rubric.strip())
        text += b"\n## Severity rubric\n" + rubric
    text += b"\n## Evidence packet\n" + packet.payload
    _require(role.strip() and len(text) <= delegate.RESPONSE_LIMIT and redact_text(text.decode()) == text.decode())
    pins = dict(mode=mode, packet_sha256=packet.digest, input_sha256=sha256(text), role_sha256=sha256(role),
                rubric_sha256=sha256(rubric), launcher_sha256=sha256(Path(__file__).read_bytes()))
    return text, ids, pins


def render_request(packet: Packet) -> bytes:
    """Canonical message bytes, before the stream envelope. Shared with offline grading."""
    return _render(packet)[0]


@dataclass(frozen=True)
class HostEvidence:
    """Measurements from a trusted launcher outside the child and its input stream."""

    parent_version: str
    worker_version: str
    native_sha256: str
    candidate: str
    model: str
    effort: str
    billing: str
    account_sha256: str
    framing_sha256: str
    context: tuple[str, ...]
    tools: tuple[str, ...]
    connectors: tuple[str, ...]
    side_effects: tuple[str, ...]
    fresh: bool


@dataclass(frozen=True)
class LoadedRequest:
    worker_id: str
    content: bytes
    observed: HostEvidence


class HostInspector(Protocol):
    """Private host integration only. No implementation is selected by the shipped workflows."""

    def selection_sha256(self, owner: str, operation_id: str) -> str:
        """Return the *current* original coordinator's independently retained synthetic grant pin."""
        ...

    def inspect(self, executable: Path, cwd: Path, env: dict, worker_id: str) -> HostEvidence:
        """Prove effective launch context, fresh identity and exact runtime before submission."""
        ...

    def loaded(self, worker_id: str) -> LoadedRequest:
        """Return receiver-bound evidence captured independently of model output and stdin writes."""
        ...


def _binary_sha256(binary):
    digest = hashlib.sha256()
    with binary.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _check_cli(binary, cwd, env, host):
    _require(_binary_sha256(binary) == host.native_sha256, "Claude executable changed")

    def output(flag):
        result = subprocess.run([str(binary), flag], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10, check=False)
        _require(result.returncode == 0 and len(result.stdout) <= delegate.RECORD_LIMIT, "Claude control check failed")
        return result.stdout.decode()

    _require(output("--version").strip() == host.worker_version + " (Claude Code)", "Claude runtime drift")
    help_flags = set(re.findall(r"(?<![\w-])--[\w-]+", output("--help")))
    needed = {flag for flag in _FLAGS if flag.startswith("--")} | {"--model", "--effort", "--session-id"}
    _require(needed <= help_flags, "Claude controls unavailable")


def _grant(owner, operation_id, pins, host):
    family, effort = _ROUTES[pins["mode"]]
    context = ("host-framing", "role", "rubric", "packet") if pins["mode"] == "adjudicate" else (
        "host-framing", "role", "packet")
    _require(host.fresh is True and host.context == context
             and host.tools == host.connectors == host.side_effects == (), "unverified Claude isolation")
    _require(host.billing == "subscription" and host.effort == effort
             and re.fullmatch(rf"claude-{family}-[a-z0-9.-]*[0-9][a-z0-9.-]*", host.model)
             and re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", host.candidate)
             and host.parent_version and host.worker_version, "unverified Claude route")
    for digest in (host.account_sha256, host.framing_sha256, host.native_sha256):
        require_sha256(digest)
    capabilities = asdict(host)
    del capabilities["candidate"]
    return dict(version=1, purpose="synthetic", scope=_SCOPE, owner=owner, operation=operation_id,
                parent="codex", provider="claude", model=host.model, effort=host.effort,
                candidate=host.candidate, parent_version=host.parent_version, worker_version=host.worker_version,
                native_sha256=host.native_sha256, capabilities_sha256=sha256(_json(capabilities)), **pins)


def _owner(store):
    owner = os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SESSION_ID")
    _require(owner and os.environ.get(CHILD_ENV) != "1" and os.environ.get("CLAUDNA_SESSION_STORE") != "0",
             "native parent unavailable")
    parent = owned_session(store, owner, "codex")
    delegate._parent(store, owner, "codex")
    facts = session_facts(load_lifecycle(parent.paths).events)
    _require(facts.status == "open" and facts.private and not parent.paths.lock.is_symlink(),
             "private original parent required")
    return parent


def _selection(store, parent, operation_id, inspector):
    _require(_owner(store).sid == parent.sid)
    pin = inspector.selection_sha256(parent.sid, operation_id)
    path = parent.paths.artifacts / (operation_id + "-referee.json")
    selected = selected_artifact(store, current_sid=parent.sid, host="codex", scope=_SCOPE,
                                 from_session=parent.sid, path=path, private_owner_only=True)
    _require(selected.status == "found" and selected.artifact_path == path, "private selection unavailable")
    raw = read_verified(store.root, path.relative_to(store.root), pin)
    _require(len(raw) <= 8192)
    record = decode_reply(raw.decode())
    _safe(raw, record)
    return record, pin


class _Observation(delegate.NativeObservation):
    """Only the expected four records in one fresh session. Never persist the raw stream."""

    def __init__(self, worker, host, text):
        super().__init__("claude")
        self.worker, self.host, self.text = worker, host, text
        self.stage = 0

    def read(self, line):
        try:
            event = decode_reply(line.decode())
            _safe(line, event)
            _require(event.get("session_id") == self.worker and event.get("parent_tool_use_id") is None)
            _require(event["type"] == ("system", "user", "assistant", "result")[self.stage])
            if self.stage == 0:
                _require(event["subtype"] == "init" and event["tools"] == [] and event["mcp_servers"] == []
                         and not any(event.get(key) for key in ("plugins", "skills", "agents"))
                         and event["model"] == self.host.model
                         and event["claude_code_version"] == self.host.worker_version)
                self.sid = self.worker
            elif self.stage == 1:
                _require(event["isReplay"] is True and event["message"] == {"role": "user", "content": self.text})
            elif self.stage == 2:
                message = event["message"]
                blocks = message["content"]
                _require(message["role"] == "assistant" and message["model"] == self.host.model
                         and message.get("stop_reason") in (None, "end_turn")
                         and isinstance(blocks, list) and len(blocks) == 1 and blocks[0]["type"] == "text")
                self.response = blocks[0]["text"]
                _require(isinstance(self.response, str) and 0 < len(self.response.encode()) <= delegate.RESPONSE_LIMIT)
            else:
                _require(event["subtype"] == "success" and event["is_error"] is False
                         and event["permission_denials"] == [] and event["stop_reason"] == "end_turn"
                         and ("modelUsage" not in event or list(event["modelUsage"]) == [self.host.model])
                         and type(event["num_turns"]) is int and event["num_turns"] == 1
                         and event["result"] == self.response)
                self.completed = True
            self.stage += 1
        except (ValueError, TypeError, IndexError, KeyError, RecursionError):
            self.invalid, self.response = True, ""


def _write(path, record):
    _require(not path.exists() and not path.is_symlink(), "existing candidate record")
    raw = _json(record)
    _safe(raw, record)
    atomic_write_text(path, raw.decode(), durable=True)
    pin = sha256(raw)
    _require(read_verified(path.parent, Path(path.name), pin) == raw)
    return pin


def _receipt(inspector, observed, state, host, message, wire, ids, diagnostic):
    valid, loaded_sha256 = False, None
    if (state["outcome"] == "completed" and observed.sent_bytes == len(wire) and not diagnostic):
        try:
            loaded = inspector.loaded(observed.worker)
            _require(loaded.worker_id == observed.worker and loaded.content == message and loaded.observed == host)
            loaded_sha256 = sha256(loaded.content)
            raw = observed.response
            _require(redact_text(raw) == raw)
            mode = "adjudicate" if host.effort == "high" else "convergence"
            reply = validate_reply(mode, raw, ids)
            _safe(_json(reply), reply)
            valid = True
        except (OSError, ValueError, TypeError, AttributeError, RuntimeError):
            pass
    # An unsafe or unusable answer contributes neither stored content nor a digest.
    reply = {"reply": observed.response} if valid else {"rejection": "unverified input, result or native evidence"}
    return dict(worker_id=observed.sid, exit_code=state["exit_code"], complete=observed.completed,
                outcome=state["outcome"], sent_bytes=observed.sent_bytes, expected_bytes=len(wire),
                loaded_sha256=loaded_sha256, valid=valid, reply_sha256=sha256(
                    observed.response.encode() if valid else _json(reply)), **reply)


def _operation(store, operation_id):
    operation = operation_path(store.root, operation_id)
    _require(operation.resolve(strict=True) == operation and operation.is_dir()
             and operation.stat().st_mode & 0o077 == 0, "private operation required")
    return operation / "referee", "referee-" + operation_id[3:]


def _launch(store, parent, inspector, packet, operation_id, cwd, directory, job, pointer):
    # Reject instead of dropping an ambient account, settings or provider override.
    _require(not any(k.startswith(("CLAUDE_", "ANTHROPIC_")) or k == "CLAUDECODE" for k in os.environ),
             "inherited Claude configuration")
    env = {k: os.environ[k] for k in ("HOME", "PATH", "LANG", "LC_ALL") if k in os.environ}
    env[CHILD_ENV] = "1"
    binary = shutil.which("claude")
    _require(binary and "HOME" in env, "Claude CLI or native home unavailable")
    binary = Path(binary).resolve(strict=True)
    worker = str(uuid.uuid4())
    message, ids, pins = _render(packet)
    grant, selection = _selection(store, parent, operation_id, inspector)
    host = inspector.inspect(binary, cwd, env.copy(), worker)
    _require(_json(grant) == _json(_grant(parent.sid, operation_id, pins, host)), "synthetic selection changed")
    _check_cli(binary, cwd, env, host)
    command = [str(binary), *_FLAGS, "--session-id", worker, "--model", host.model, "--effort", host.effort]
    wire = _json({"type": "user", "session_id": worker, "parent_tool_use_id": None,
                  "message": {"role": "user", "content": message.decode()}}) + b"\n"
    _safe(wire, {})
    directory.mkdir(mode=0o700)
    intent = dict(grant, authorization_sha256=selection, job_id=job, expected_worker=worker)
    intent_pin = _write(directory / "intent.json", intent)
    _require(not any(cwd.iterdir()) and _render(packet)[2] == pins
             and _selection(store, parent, operation_id, inspector) == (grant, selection)
             and _binary_sha256(binary) == host.native_sha256
             and inspector.inspect(binary, cwd, env.copy(), worker) == host, "launch evidence changed")
    state, payload = delegate._start_job(parent, pointer, job, parent_provider="codex", provider="claude",
                                         cwd=str(cwd), base=host.candidate)
    # Lost cancellation or wait leaves Delegate's running pointer intact.
    started = time.monotonic_ns()
    code, observed, timed_out, diagnostic = delegate._exchange(
        command, cwd, env, wire, 300, _Observation(worker, host, message.decode()),
    )
    elapsed = (time.monotonic_ns() - started) // 1_000_000
    outcome = ("cancelled" if observed.cancelled else "timeout" if timed_out else
               "protocol_error" if observed.invalid else "completed" if code == 0
               and observed.sid and observed.completed and not observed.failed else "failed")
    state.update(exit_code=code, outcome=outcome, child_sid=observed.sid, phase="finished")
    delegate._save_payload(payload, state)
    try:
        result = _receipt(inspector, observed, state, host, message, wire, ids, diagnostic or any(cwd.iterdir()))
        result["elapsed_ms"] = elapsed
        result["wait_sha256"] = sha256(_json(dict(job_id=job, intent_sha256=intent_pin, **result)))
        _require(_selection(store, parent, operation_id, inspector) == (grant, selection))
        path = parent.paths.artifacts / (job + ".json")
        receipt_pin = _write(path, dict(intent, **result))
        binding = dict(job_id=job, owner=parent.sid, operation=operation_id, scope=_SCOPE,
                       intent_sha256=intent_pin, artifact=str(path.relative_to(store.root)), sha256=receipt_pin)
        pin = _write(directory / "binding.json", binding)
        _require(_read_bound(store, parent, operation_id, pin, inspector) == dict(intent, **result))
    finally:
        # Storage failure makes the decision unknown, never the observed exit.
        delegate._finalize(store, pointer, payload, state)
    return pin


def run_candidate(store: SessionStore, *, operation_id: str, packet: Packet, inspector: HostInspector) -> str:
    """Consume one synthetic operation. Return its private binding digest, never a ruling."""
    parent = _owner(store)
    directory, job = _operation(store, operation_id)
    slot = ensure_dir(store.root / "delegation")
    _require(not slot.is_symlink() and not (slot / ".lock").is_symlink())
    with exclusive_lock(slot / ".lock", blocking=False) as acquired:
        pointer = slot / "active.json"
        _require(acquired and delegate._reconcile_locked(store, pointer)["outcome"] in delegate.LAUNCHABLE,
                 "Delegate slot unavailable")
        payload = parent.paths.delegation_record(job)
        _require(not (directory.exists() or directory.is_symlink() or payload.exists() or payload.is_symlink()
                      or parent.paths.delegation.is_symlink() or job in delegate._history(parent)[1]),
                 "previous or uncertain candidate attempt")
        cwd = Path(tempfile.mkdtemp(prefix="referee-"))
        try:
            return _launch(store, parent, inspector, packet, operation_id, cwd, directory, job, pointer)
        finally:
            # Preserve the workspace on ambiguous exit or unexpected writes.
            if not pointer.exists() and not any(cwd.iterdir()):
                cwd.rmdir()


def _read_bound(store, parent, operation_id, pin, inspector):
    directory, job = _operation(store, operation_id)
    grant, selection = _selection(store, parent, operation_id, inspector)

    def read(path, digest):
        return decode_reply(read_verified(store.root, path.relative_to(store.root), digest).decode())

    binding = read(directory / "binding.json", pin)
    path = parent.paths.artifacts / (job + ".json")
    _require(binding["owner"] == parent.sid and binding["job_id"] == job
             and binding["operation"] == operation_id and binding["scope"] == _SCOPE
             and binding["artifact"] == str(path.relative_to(store.root)))
    intent = read(directory / "intent.json", binding["intent_sha256"])
    result = read(path, binding["sha256"])
    expected = dict(grant, authorization_sha256=selection, job_id=job, expected_worker=intent["expected_worker"])
    _require(intent == expected and all(result[k] == value for k, value in intent.items()))
    return result


def read_candidate(store, *, operation_id, binding_sha256, inspector):
    """Reopen under original authority. A terminal answer still needs explicit disposition."""
    parent = _owner(store)
    result = _read_bound(store, parent, operation_id, binding_sha256, inspector)
    job = result["job_id"]
    state = delegate._read_record(parent.paths.delegation_record(job))
    _require(delegate._valid_payload(store, state) and delegate._terminal(state) and state["coordination_cleared"]
             and state["job_id"] == job and state["parent_sid"] == parent.sid and state["provider"] == "claude"
             and state["child_sid"] == result["worker_id"] and state["base"] == result["candidate"]
             and state["exit_code"] == result["exit_code"] and state["outcome"] == result["outcome"])
    history = delegate._history(parent)
    phases = delegate._phases(state, history)
    _require({"started", "finished", "cleaned"} <= phases and ("link" in phases or not state["child_sid"]),
             "missing original Delegate finish")
    result.update(disposition=None, settlement_sha256=None)
    for event in history[1][job]:
        if event.get("phase") in ("accepted", "rejected"):
            _require(event["summary"].startswith("referee " + binding_sha256 + " "))
            result["disposition"] = event["phase"]
            result["settlement_sha256"] = sha256(_json(event))
            if event["phase"] == "rejected":
                result.pop("reply", None)
    return result


def settle_candidate(store, *, operation_id, binding_sha256, inspector, decision, evidence_sha256):
    """Record a parent's independent check. No authority comes from the answer or a caller ID."""
    _require(decision in ("accepted", "rejected"))
    require_sha256(evidence_sha256)
    parent = _owner(store)

    def check():
        result = read_candidate(store, operation_id=operation_id, binding_sha256=binding_sha256, inspector=inspector)
        _require(result["disposition"] in (None, decision)
                 and (decision == "rejected" or result["valid"] is True), "invalid settlement")
        return result

    result = check()
    summary = f"referee {binding_sha256} {evidence_sha256}"
    data = dict(provider="claude", child_sid=result["worker_id"], exit_code=result["exit_code"],
                outcome=result["outcome"], job_id=result["job_id"], phase=decision, cleanup="complete", summary=summary)
    return parent._append_once("delegation.updated", data, ("job_id", "phase"), referee_guard=check)
