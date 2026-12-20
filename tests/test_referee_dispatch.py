"""Offline synthetic candidate driver. A fake executable and host, never a live provider."""

from __future__ import annotations

import io
import json
import os
import sys
from dataclasses import replace

import pytest
from conftest import ACTOR, ORIGIN

from claudna import delegation, referee_dispatch as dispatch
from claudna.referee import AdjudicationPacket, ConvergencePacket
from claudna.session_store.continuity import write_context
from claudna.session_store.fsio import allocate_operation, ensure_dir, exclusive_lock
from claudna.session_store.review_snapshot import sha256
from claudna.session_store.store import StoreError, record_delegation

SECRET = "sk-ant-" + "A" * 30
WORKER = r"""
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
if args == ["--version"]:
    print("2.1.353 (Claude Code)")
    sys.exit()
if args == ["--help"]:
    print(controls)
    sys.exit()
with Path(marker).open("a") as f:
    f.write("launch\n")
assert not any(Path.cwd().iterdir())
assert not ({"CODEX_THREAD_ID", "PARENT_MARKER", "CLAUDE_SESSION_ID", "ANSWER_KEY"} & os.environ.keys())
assert os.environ["CLAUDNA_SESSION_CHILD"] == "1"
assert args[args.index("--tools")+1] == ""
assert "--strict-mcp-config" in args and "--no-session-persistence" in args
assert "--include-hook-events" in args and "--disable-slash-commands" in args
assert not {"--safe-mode", "--bare", "--settings", "--restricted", "--resume"} & set(args)
sid = args[args.index("--session-id")+1]
model = args[args.index("--model")+1]
if action == "early":
    os.close(0)
    sys.exit()
request = json.loads(sys.stdin.buffer.read())
assert request["session_id"] == sid
Path(capture).write_text(request["message"]["content"])

def send(kind, **kw):
    print(json.dumps(dict(type=kind, session_id=sid, **kw)))

send("system", subtype="init", tools=["Read"] if action == "tools" else [], mcp_servers=[],
     model=model, claude_code_version="2.1.353")
send("user", isReplay=True, message=request["message"])
if action == "different":
    sid = "unexpected"
if action == "tool-event":
    send("tool_use", name="Read")
if action == "diagnostic":
    print(secret, file=sys.stderr)
if action == "unsafe":
    answer = answer.replace("Reason", secret)
if action == "escaped":
    answer = answer.replace("Reason", secret.replace("a", "\\u0061"))
if action == "masked":
    answer = answer.replace("Reason", "\\u005bREDACTED\\u005d")
if action == "invalid":
    answer = '{"decision":"rated"}'
send("assistant", message=dict(role="assistant", model="wrong" if action == "model" else model,
                               content=[dict(type="text", text=answer)]))
if action != "missing":
    send("result", subtype="success", is_error=False, result=answer, num_turns=1,
         permission_denials=[{}] if action == "denied" else [],
         stop_reason="max_tokens" if action == "truncated" else "end_turn")
if action == "extra":
    send("user")
sys.exit(1 if action == "nonzero" else 0)
"""


class FakeInspector:
    def selection_sha256(self, owner, operation_id):
        assert owner == "parent" and operation_id == self.operation_id
        return self.pin

    def inspect(self, executable, cwd, env, worker_id):
        self.worker = worker_id
        return self.host

    def loaded(self, worker_id):
        assert worker_id == self.worker
        return dispatch.LoadedRequest(worker_id, self.capture.read_bytes(), self.host)

    def launch(self):
        return dispatch.run_candidate(self.store, operation_id=self.operation_id, packet=self.packet, inspector=self)

    def read(self, pin):
        return dispatch.read_candidate(self.store, operation_id=self.operation_id, binding_sha256=pin, inspector=self)

    def settle(self, pin, decision):
        return dispatch.settle_candidate(self.store, operation_id=self.operation_id, binding_sha256=pin,
                                         inspector=self, decision=decision, evidence_sha256="a" * 64)


@pytest.fixture
def prepare(store, tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith(("CLAUDE_", "ANTHROPIC_")) or key in ("CLAUDECODE", "CLAUDNA_SESSION_CHILD",
                                                               "CLAUDNA_SESSION_STORE"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("CODEX_THREAD_ID", "parent")
    monkeypatch.setenv("PARENT_MARKER", "parent-marker")
    monkeypatch.setenv("ANSWER_KEY", "hidden-key")
    monkeypatch.setenv("PATH", str(tmp_path))
    parent = store.session("parent")
    parent.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=None, agent_cli="codex")
    parent.set_private(True)
    write_context(store, current_sid=parent.sid, host="codex", scope=dispatch._SCOPE, privacy="private")
    ensure_dir(parent.paths.artifacts)
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / "referee.md").write_text("Use the supplied packet only.\n")
    (inputs / "severity-categories.md").write_text("Apply the severity rubric.\n")
    monkeypatch.setattr(dispatch, "_INPUTS", inputs)

    def create(action="ok", mode="adjudicate"):
        inspector = FakeInspector()
        inspector.store, inspector.parent = store, parent
        inspector.operation = allocate_operation(store.root, label="synthetic")
        inspector.operation_id = inspector.operation.name
        inspector.marker, inspector.capture = tmp_path / "marker", tmp_path / "request"
        inspector.binary = tmp_path / "claude"
        evidence = [{"id": "E1", "excerpt": "Neutral fact"}]
        if mode == "adjudicate":
            model, effort = "claude-fable-1-test", "high"
            context = ("host-framing", "role", "rubric", "packet")
            obj = dict(mode=mode, evidence=evidence, requirement="Keep the row.", exclusions=[], trigger="Save",
                       expected="Row saved", actual="Row dropped", rubric="Use demonstrated impact.")
            answer = {"decision": "rated", "severity": "High", "evidence": ["E1"], "reason": "Reason"}
            packet_type = AdjudicationPacket
        else:
            model, effort = "claude-sonnet-1-test", "medium"
            context = ("host-framing", "role", "packet")
            item = dict(id="F1", impact=["Low"], evidence_ids=["E1"], proposed_fix="Reword",
                        change_surface="Label", verification_burden="Check label")
            obj = dict(mode=mode, evidence=evidence, objective="Clear label", exclusions=[], review_target=2,
                       current_round=1, prior_rounds=0, remaining_review_slots=1, remaining_budget="One round",
                       stop_needs_independent_recheck=False, downstream_dependencies=[], incremental_cost_estimate=None,
                       advisories=[item], verified_closures=[], observed_regressions=[])
            answer = {"decision": "stop", "ids": [], "reason": "Reason"}
            packet_type = ConvergencePacket
        raw = dispatch._json(obj)
        inspector.packet = packet_type(raw, sha256(raw))
        inspector.answer = json.dumps(answer)
        controls = " ".join(dispatch._FLAGS) + " --model --effort --session-id"
        stub = dict(marker=str(inspector.marker), capture=str(inspector.capture), secret=SECRET,
                    action=action, answer=inspector.answer, controls="" if action == "no-controls" else controls)
        inspector.binary.write_text(f"#!{sys.executable}\n" + "".join(f"{k}={v!r}\n" for k, v in stub.items()) + WORKER)
        inspector.binary.chmod(0o700)
        inspector.host = dispatch.HostEvidence(
            "test-host", "2.1.353", sha256(inspector.binary.read_bytes()), "1" * 40, model, effort,
            "subscription", "2" * 64, "3" * 64, context, (), (), (), True,
        )
        pins = dispatch._render(inspector.packet)[2]
        grant = dispatch._grant(parent.sid, inspector.operation_id, pins, inspector.host)
        inspector.grant_path = parent.paths.artifacts / (inspector.operation_id + "-referee.json")
        inspector.pin = dispatch._write(inspector.grant_path, grant)
        return inspector

    return create


@pytest.mark.parametrize("mode", ["adjudicate", "convergence"])
def test_offline_candidate_preserves_exact_safe_reply_and_locked_disposition(prepare, mode, monkeypatch):
    driver = prepare(mode=mode)
    original = os.write

    def short_write(fd, data):
        return original(fd, data[:7]) if len(data) > 7 else original(fd, data)

    monkeypatch.setattr(os, "write", short_write)
    pin = driver.launch()
    result = driver.read(pin)
    assert driver.capture.read_bytes() == dispatch.render_request(driver.packet)
    assert (b"Apply the severity rubric." in driver.capture.read_bytes()) == (mode == "adjudicate")
    assert result["loaded_sha256"] == result["input_sha256"] == sha256(driver.capture.read_bytes())
    assert result["valid"] and result["complete"] and result["sent_bytes"] == result["expected_bytes"]
    assert result["reply"] == driver.answer and result["reply_sha256"] == sha256(driver.answer.encode())
    assert result["disposition"] is None
    assert result["elapsed_ms"] > 0 and len(result["wait_sha256"]) == 64
    assert driver.settle(pin, "accepted") == driver.settle(pin, "accepted")
    assert driver.read(pin)["disposition"] == "accepted"
    assert len(driver.read(pin)["settlement_sha256"]) == 64
    with pytest.raises(dispatch.Unsupported):
        driver.settle(pin, "rejected")
    with pytest.raises(dispatch.Unsupported):
        driver.launch()
    assert driver.marker.read_text() == "launch\n"
    assert delegation.reconcile(driver.store)["outcome"] == "idle"


@pytest.mark.parametrize("change", [
    {"tools": ("Read",)}, {"connectors": ("external",)}, {"side_effects": ("write",)},
    {"context": ("host-framing", "role", "rubric", "packet", "project")},
    {"context": ("host-framing", "role", "rubric", "packet", "parent")},
    {"fresh": False}, {"model": "fable"}, {"billing": "other"}, {"worker_version": "changed"},
    {"native_sha256": "0" * 64}, {"effort": "medium"},
])
def test_no_launch_on_missing_isolation_or_route_drift(prepare, change):
    driver = prepare()
    driver.host = replace(driver.host, **change)
    with pytest.raises(dispatch.Unsupported):
        driver.launch()
    assert not driver.marker.exists()


def test_closed_delegate_request_and_settlement_paths(prepare, monkeypatch, capsys):
    driver = prepare()
    pin = driver.launch()
    receipt = driver.read(pin)
    payload = {"parent_sid": "parent", "provider": "claude", "referee": {"operation": driver.operation_id}}
    for verb in ("run", "settle"):
        if verb == "settle":
            payload = {"parent_sid": "parent", "job_id": receipt["job_id"], "decision": "accepted", "evidence": "ok"}
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode())))
        assert delegation.main([verb, "--root", str(driver.store.root), "--request", "-"]) == 1
        assert json.loads(capsys.readouterr().out)["outcome"] == "blocked"
    state = delegation._read_record(driver.parent.paths.delegation_record(receipt["job_id"]))
    data = delegation._data(state, cleanup="complete", summary="unchecked")
    with pytest.raises(StoreError):
        record_delegation(driver.parent, receipt["job_id"], "rejected", data)
    with pytest.raises(StoreError):
        driver.parent.append("delegation.updated", dict(data, phase="accepted", job_id=receipt["job_id"]))
    assert driver.read(pin)["disposition"] is None
    monkeypatch.setenv("CODEX_THREAD_ID", "successor")
    with pytest.raises(ValueError):
        driver.settle(pin, "accepted")
    assert driver.marker.read_text() == "launch\n"


def test_revoked_authority_rechecked_under_original_writer_lock(prepare, monkeypatch):
    driver = prepare()
    pin = driver.launch()
    current = driver.selection_sha256

    def revoke_under_lock(owner, operation):
        with exclusive_lock(driver.parent.paths.lock, blocking=False) as acquired:
            if not acquired:
                return "0" * 64
        return current(owner, operation)

    monkeypatch.setattr(driver, "selection_sha256", revoke_under_lock)
    with pytest.raises(ValueError):
        driver.settle(pin, "accepted")
    assert driver.read(pin)["disposition"] is None
    monkeypatch.setattr(driver, "selection_sha256", current)
    driver.settle(pin, "rejected")
    assert "reply" not in driver.read(pin)


@pytest.mark.parametrize("failure", ["no-controls", "role", "owner", "billing", "sensitive", "oversize", "busy"])
def test_prelaunch_refusal(prepare, monkeypatch, failure):
    driver = prepare(failure)
    if failure == "role":
        (dispatch._INPUTS / "referee.md").write_text("Drift")
    elif failure == "owner":
        monkeypatch.delenv("CODEX_THREAD_ID")
    elif failure == "billing":
        monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    elif failure in ("sensitive", "oversize"):
        raw = driver.packet.payload.replace(b"Neutral fact", SECRET.encode() if failure == "sensitive" else b"x" * 65500)
        driver.packet = AdjudicationPacket(raw, sha256(raw))
    lock = ensure_dir(driver.store.root / "delegation") / ".lock" if failure == "busy" else driver.operation / "test.lock"
    with exclusive_lock(lock), pytest.raises(ValueError):
        driver.launch()
    assert not driver.marker.exists()
    assert not (driver.operation / "referee").exists()


@pytest.mark.parametrize("target", ["binding", "intent", "artifact", "selection", "finish"])
def test_private_recovery_requires_original_binding_and_finish(prepare, target):
    driver = prepare()
    pin = driver.launch()
    driver.settle(pin, "accepted")
    directory = driver.operation / "referee"
    if target == "finish":
        log = driver.parent.paths.lifecycle
        log.write_bytes(b"".join(line for line in log.read_bytes().splitlines(keepends=True)
                                 if json.loads(line)["data"].get("phase") != "finished"))
    else:
        if target == "artifact":
            path = driver.store.root / json.loads((directory / "binding.json").read_bytes())["artifact"]
        elif target == "selection":
            path = driver.grant_path
        else:
            path = directory / (target + ".json")
        assert path.stat().st_mode & 0o777 == 0o600
        path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError):
        driver.read(pin)
    with pytest.raises(ValueError):
        driver.launch()
    assert driver.marker.read_text() == "launch\n"


def test_binding_loss_clears_terminated_slot_without_resubmission(prepare, monkeypatch):
    driver = prepare()
    original = dispatch._write

    def fail_binding(path, record):
        if path.name == "binding.json":
            raise OSError("simulated write failure")
        return original(path, record)

    monkeypatch.setattr(dispatch, "_write", fail_binding)
    with pytest.raises(OSError):
        driver.launch()
    assert delegation.reconcile(driver.store)["outcome"] == "idle"
    with pytest.raises(dispatch.Unsupported):
        driver.launch()
    assert driver.marker.read_text() == "launch\n"


def test_uncertain_exit_blocks_the_shared_slot(prepare, monkeypatch):
    driver = prepare()

    def broken_wait(*args):
        raise OSError("unobserved wait")

    monkeypatch.setattr(delegation, "_exchange", broken_wait)
    with pytest.raises(OSError):
        driver.launch()
    assert delegation.reconcile(driver.store)["category"] == "unresolved_worker"
    with pytest.raises(dispatch.Unsupported):
        driver.launch()
    assert not driver.marker.exists()


def test_short_delivery_with_a_plausible_success_never_qualifies(prepare, monkeypatch):
    driver = prepare()
    original = os.write
    stream_fd = None

    def break_last_byte(fd, data):
        nonlocal stream_fd
        if isinstance(data, bytes) and data.startswith(b'{"message":'):
            stream_fd = fd
            return original(fd, data[:-1])
        if fd == stream_fd and data == b"\n":
            stream_fd = None
            raise BrokenPipeError
        return original(fd, data)

    monkeypatch.setattr(os, "write", break_last_byte)
    pin = driver.launch()
    result = driver.read(pin)
    assert result["outcome"] == "completed" and result["exit_code"] == 0
    assert result["sent_bytes"] == result["expected_bytes"] - 1
    assert not result["valid"] and "reply" not in result
    with pytest.raises(dispatch.Unsupported):
        driver.launch()
    assert driver.marker.read_text() == "launch\n"


def test_renderer_rejects_unexpected_labels_or_private_context(prepare):
    driver = prepare()
    data = json.loads(driver.packet.payload)
    data["answer_key"] = "hidden"
    raw = dispatch._json(data)
    with pytest.raises(dispatch.Unsupported):
        dispatch.render_request(AdjudicationPacket(raw, sha256(raw)))


@pytest.mark.parametrize("action", [
    "early", "tools", "denied", "model", "different", "tool-event", "missing", "extra", "truncated",
    "unsafe", "escaped", "masked", "invalid", "diagnostic", "nonzero", "missing-load", "partial-load", "runtime-drift",
])
def test_bad_evidence_is_only_a_safe_rejection(prepare, action):
    driver = prepare(action, mode="convergence")
    if action == "missing-load":
        driver.loaded = lambda worker: None
    if action == "partial-load":
        driver.loaded = lambda worker: dispatch.LoadedRequest(worker, driver.capture.read_bytes()[:-1], driver.host)
    if action == "runtime-drift":
        driver.loaded = lambda worker: dispatch.LoadedRequest(
            worker, driver.capture.read_bytes(), replace(driver.host, worker_version="other"),
        )
    pin = driver.launch()
    result = driver.read(pin)
    assert not result["valid"] and "reply" not in result
    assert result["reply_sha256"] == sha256(dispatch._json({"rejection": result["rejection"]}))
    with pytest.raises(dispatch.Unsupported):
        driver.settle(pin, "accepted")
    driver.settle(pin, "rejected")
    assert driver.read(pin)["disposition"] == "rejected"
    for path in driver.store.root.rglob("*"):
        if path.is_file():
            assert SECRET.encode() not in path.read_bytes() and b"Reason" not in path.read_bytes()
    with pytest.raises(dispatch.Unsupported):
        driver.launch()
    assert driver.marker.read_text() == "launch\n"
