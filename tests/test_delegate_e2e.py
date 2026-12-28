"""Exercise the packaged hooks and public Delegate commands with fixture native executables."""
from __future__ import annotations

import hashlib
import json
import os
import runpy
import shlex
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures"
SID = "00000000-0000-4000-8000-000000000001"
EVAL_SCRIPT = "harness/delegate.py"


@pytest.fixture
def harness(tmp_path):
    home, tmp, bin_dir = (tmp_path / name for name in ("home", "tmp", "bin"))
    for directory in (home, tmp, bin_dir):
        directory.mkdir()
    env = {
        "HOME": str(home), "TMPDIR": str(tmp), "PATH": os.pathsep.join(
            (str(bin_dir), str(Path(sys.executable).parent), "/usr/bin", "/bin")),
        "CODEX_THREAD_ID": SID, "CODEX_SESSION_ID": SID,
        "GIT_CONFIG_NOSYSTEM": "1", "CLAUDNA_SESSION_SUMMARY": "0", "CLAUDNA_HARVEST": "0",
        "PLUGIN_ROOT": str(ROOT), "FIXTURE_ROOT": str(FIXTURES), "WORKER_STARTED": str(tmp_path / "worker-started"),
    }
    # Put only this executable at the head of PATH. Missing fixtures cannot fall through to a real provider.
    for provider in ("claude", "codex"):
        shim = bin_dir / provider
        shim.write_text("""#!/usr/bin/env python3
import json
import os
import shutil
import sys
import time
from pathlib import Path

provider = Path(sys.argv[0]).name
if sys.argv[1:] == (["auth", "status"] if provider == "claude" else ["login", "status"]):
    with Path(os.environ["STATUS_CALLS"]).open("a") as calls:
        print(provider, file=calls)
    print("private login details")
    sys.exit(int(provider in os.environ.get("SIGNED_OUT", "").split()))
assert os.environ["CLAUDNA_SESSION_CHILD"] == "1"
assert "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS" not in os.environ
assert "Bounded task. Own only: probe.txt." in sys.stdin.read()
if expected_config := os.environ.get("EXPECTED_GIT_CONFIG"):
    assert os.environ.get("GIT_CONFIG_GLOBAL") == expected_config
    assert "GIT_DIR" not in os.environ and "GIT_INDEX_FILE" not in os.environ
if edit := os.environ.get("FIXTURE_EDIT"):
    assert Path("probe.txt").read_text() == "caller"
    assert Path("new.txt").read_text() == "new"
    Path("probe.txt").write_text(edit)
Path(os.environ["WORKER_STARTED"]).touch()
if release := os.environ.get("RELEASE_WORKER"):
    while not Path(release).exists():
        time.sleep(0.02)
if os.environ.get("FIXTURE_MODE") == "timeout":
    time.sleep(30)
records = json.loads((Path(os.environ["FIXTURE_ROOT"]) / "delegation" / (provider + ".json")).read_text())["records"]
if provider == "claude":
    assert sys.argv[1:] == ["--print", "--output-format", "json", "--permission-prompts", "none",
                            "--tools", "Read,Glob,Grep"]
    answer = Path("probe.txt").read_text().strip()
    mode = os.environ.get("FIXTURE_MODE")
    if mode == "broken-git":
        shutil.rmtree(".git")
    if mode == "padded-answer":
        answer = " " + answer + " "
    records[-1]["result"] = "wrong answer" if mode == "wrong-answer" else answer
else:
    assert sys.argv[1:] == ["exec", "--sandbox", os.environ.get("SANDBOX", "read-only"), "--json", "-"]
for record in records:
    print(json.dumps(record), flush=True)
""", encoding="utf-8")
        shim.chmod(0o700)
    return env


def process(harness, command, *, payload=None, cwd=None):
    return subprocess.run(
        command, input=json.dumps(payload) if payload is not None else "", cwd=cwd or harness["HOME"],
        env=harness, capture_output=True, text=True, timeout=40,
    )


def cli(harness, script, *args, payload=None, cwd=None):
    result = process(harness, [sys.executable, "-B", "-S", str(ROOT / "scripts" / script), *map(str, args)],
                     payload=payload, cwd=cwd)
    assert result.stderr == ""
    assert result.stdout, result
    return result.returncode, json.loads(result.stdout)


def capture_parent(harness, provider="codex", *, sid=SID):
    transcript = Path(harness["HOME"]) / f"{sid}.jsonl"
    transcript.touch()
    payload = {"source": "startup", "hook_event_name": "SessionStart"}
    if provider == "codex":
        startup = next((FIXTURES / "codex").glob("sessionstart-startup-*.json"))
        payload.update(json.loads(startup.read_text()))
        hooks_file, root_var = "codex-hooks.json", "${PLUGIN_ROOT}"
    else:
        hooks_file, root_var = "hooks.json", "${CLAUDE_PLUGIN_ROOT}"
    payload.update(session_id=sid, cwd=harness["HOME"], transcript_path=str(transcript))
    hooks = json.loads((ROOT / "plugin-hooks" / hooks_file).read_text())
    command, = (hook["command"] for group in hooks["hooks"]["SessionStart"]
                for hook in group["hooks"] if "session-store.sh" in hook.get("command", ""))
    argv = [part.replace(root_var, harness["PLUGIN_ROOT"]) for part in shlex.split(command)]
    result = process(harness, argv, payload=payload)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def claude_shell(harness, sid):
    env = dict(harness, CLAUDE_SESSION_ID=sid)
    env.pop("CODEX_THREAD_ID")
    env.pop("CODEX_SESSION_ID")
    return env


def test_scoped_handoff_round_trip_across_captured_hosts(harness):
    """Use real packaged SessionStart commands and a fresh store CLI process at each step."""
    harness["CLAUDNA_HANDOFF_LEGACY_COPY"] = "0"
    home = Path(harness["HOME"])
    scope = f"workspace:{home.resolve()}"
    store = [sys.executable, "-B", "-S", str(ROOT / "lib/claudna/session_store")]

    def write(env, host, sid, note):
        text = (f"---\ncwd: {home.resolve()}\nlast_updated: 2026-11-16T12:00:00Z\nschema_version: 2\n---\n"
                f"## Next Steps\n- 2026-11-16T12:00:00Z — {note}\n")
        result = subprocess.run([*store, "handoff-write", "--session", sid, "--host", host, "--json"],
                                cwd=home, env=env, input=text, text=True, capture_output=True, timeout=10, check=True)
        record = json.loads(result.stdout)
        assert record["publish"]["status"] == "published" and record["legacy_copy"]["status"] == "off"
        path = home / ".claudna/sessions" / sid / "handoff.md"
        assert Path(record["handoff_path"]) == path and path.read_text() == text
        return path

    def resolve(env, host, sid):
        result = process(env, [*store, "continuity", "resolve", "--host", host, "--session", sid,
                               "--scope", scope, "--kind", "handoff", "--workflow", "session", "--json"])
        return json.loads(result.stdout)

    capture_parent(harness)
    first = write(harness, "codex", SID, "Original")
    saved = first.read_bytes()
    claude = claude_shell(harness, "claude-middle")
    capture_parent(claude, "claude", sid="claude-middle")
    wrong = resolve(dict(claude, CLAUDE_SESSION_ID="other"), "claude", "claude-middle")
    assert wrong["status"] == "unavailable" and not wrong["handoff_path"]
    found = resolve(claude, "claude", "claude-middle")
    assert found["source_sid"] == SID and found["handoff_path"] == str(first)
    second = write(claude, "claude", "claude-middle", "Continuation")
    fresh = dict(harness, CODEX_THREAD_ID="codex-next", CODEX_SESSION_ID="codex-next")
    capture_parent(fresh, sid="codex-next")
    found = resolve(fresh, "codex", "codex-next")
    assert found["source_sid"] == "claude-middle" and found["handoff_path"] == str(second)
    assert first.read_bytes() == saved and not (home / ".claude/session.md").exists()


@pytest.mark.parametrize(("mode", "outcome", "decision"), [
    ("", "completed", "accepted"),
    ("wrong-answer", "completed", "rejected"),
    ("padded-answer", "completed", "rejected"),
    ("broken-git", "completed", "rejected"),
    ("timeout", "timeout", "rejected"),
])
def test_codex_to_claude_eval(harness, tmp_path, mode, outcome, decision):
    capture_parent(harness)
    harness["FIXTURE_MODE"] = mode
    workspace = tmp_path / "owned workspace"
    rc, report = cli(harness, EVAL_SCRIPT, "--workspace", workspace, "--deadline",
                     5 if mode == "timeout" else 8)
    assert rc == (0 if decision == "accepted" else 1), report
    assert report["parent"] == {"outcome": "ready", "parent_provider": "codex"}
    assert report["worker"]["outcome"] == outcome
    assert report["checks"]["exact_answer"] is (mode in ("", "broken-git"))
    assert report["checks"]["workspace_unchanged"] is (None if mode == "broken-git" else True)
    assert report["checks"]["permission_denials"] == (0 if mode == "timeout" else 1)
    assert ("workspace_error" in report["checks"]) is (mode == "broken-git")
    assert report["settlement"] == {"requested": decision, "exit_code": 0, "verified": True}
    assert Path(harness["WORKER_STARTED"]).exists()
    _, status = cli(harness, "delegate.py", "status", "--parent", SID)
    assert status["active"] is None
    job, = status["delegations"]
    assert (job["outcome"], job["decision"], job["cleanup"]) == (outcome, decision, "complete")
    if mode == "broken-git":
        assert "Workspace verification failed" in job["evidence"]
    state = Path(harness["HOME"]) / ".claudna"
    payload_path = state / "sessions" / SID / "delegation" / f"{job['job_id']}.json"
    assert json.loads(payload_path.read_text())["coordination_cleared"] is True
    if job["child_sid"]:
        assert job["native_only"] is True
        assert not (state / "sessions" / job["child_sid"]).exists()


@pytest.mark.parametrize(("active", "released"), [
    (None, True), ({"job_id": "own"}, False), ({"job_id": "peer"}, True),
    ({"version": 2, "jobs": [{"job_id": "peer"}, {"job_id": "own"}]}, False),
    ({"version": 2, "jobs": [{"job_id": "peer"}]}, True),
    ({"version": 2, "jobs": [{}]}, False),
])
def test_evaluation_verifies_its_own_job_left_the_index(active, released):
    harness = runpy.run_path(str(ROOT / "scripts" / EVAL_SCRIPT))
    assert harness["job_released"](active, "own") is released


def test_eval_uses_disposable_git_even_with_inherited_repository(harness, tmp_path):
    capture_parent(harness)
    foreign = tmp_path / "foreign"
    assert process(harness, ["git", "init", "-q", str(foreign)]).returncode == 0
    index = foreign / ".git" / "index"
    config = tmp_path / "user-git-config"
    config.touch()
    harness.update(GIT_DIR=str(foreign / ".git"), GIT_WORK_TREE=str(foreign), GIT_INDEX_FILE=str(index),
                   GIT_CONFIG_GLOBAL=str(config), EXPECTED_GIT_CONFIG=str(config))
    workspace = tmp_path / "owned"
    rc, report = cli(harness, EVAL_SCRIPT, "--workspace", workspace)
    assert rc == 0 and report["passed"], report
    assert (workspace / ".git" / "index").is_file() and not index.exists()


def test_terminating_eval_cancels_and_reaps_delegate(harness, tmp_path):
    capture_parent(harness)
    harness["FIXTURE_MODE"] = "timeout"
    script = ROOT / "scripts" / EVAL_SCRIPT
    command = [sys.executable, "-B", "-S", str(script), "--workspace", str(tmp_path / "owned"), "--deadline", "30"]
    with subprocess.Popen(command, cwd=harness["HOME"], env=harness, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True) as process_handle:
        try:
            started = Path(harness["WORKER_STARTED"])
            deadline = time.monotonic() + 20
            while not started.exists() and process_handle.poll() is None and time.monotonic() < deadline:
                time.sleep(0.02)
            assert started.exists()
            process_handle.terminate()
            stdout, stderr = process_handle.communicate(timeout=10)
        finally:
            if process_handle.poll() is None:
                process_handle.kill()
    assert process_handle.returncode == 1 and not stderr
    report = json.loads(stdout)
    assert report["worker"]["outcome"] == "cancelled"
    assert report["settlement"] == {"requested": "rejected", "exit_code": 0, "verified": True}


@pytest.mark.parametrize(("changes", "reason"), [
    ({"CODEX_THREAD_ID": "", "CODEX_SESSION_ID": ""}, "missing_native_identity"),
    ({"CODEX_SESSION_ID": "other-parent"}, "conflicting_native_identity"),
    ({"CODEX_THREAD_ID": "../escape", "CODEX_SESSION_ID": ""}, "invalid_native_identity"),
    ({"CLAUDNA_SESSION_STORE": "0"}, "session_store_disabled"),
    ({"CLAUDNA_SESSION_CHILD": "1"}, "delegated_child"),
    ({}, "parent_not_captured"),
])
def test_unresolved_parent_stops_before_fixture_or_worker(harness, tmp_path, changes, reason):
    harness.update(changes)
    workspace = tmp_path / "must-not-be-created"
    rc, report = cli(harness, EVAL_SCRIPT, "--workspace", workspace)
    assert rc == 1 and report["parent"]["outcome"] == "blocked"
    assert report["parent"]["reason"] == reason
    if reason == "parent_not_captured":
        assert report["parent"]["capture_state"] == "absent"
    assert not workspace.exists()
    assert not Path(harness["WORKER_STARTED"]).exists()
    assert not (Path(harness["HOME"]) / ".claudna").exists()


def test_new_codex_parent_requires_its_own_session_start(harness, tmp_path):
    prior_sid = "00000000-0000-4000-8000-000000000002"
    capture_parent(harness, sid=prior_sid)
    store = Path(harness["HOME"]) / ".claudna"
    prior_lifecycle = store / "sessions" / prior_sid / "lifecycle.jsonl"
    prior_before = prior_lifecycle.read_bytes()
    workspace = tmp_path / "owned"

    rc, report = cli(harness, EVAL_SCRIPT, "--workspace", workspace)
    assert rc == 1, report
    assert report["parent"]["reason"] == "parent_not_captured", report
    assert report["parent"]["capture_state"] == "absent"
    assert "worker" not in report
    assert not workspace.exists()
    assert not Path(harness["WORKER_STARTED"]).exists()
    assert not (store / "delegation" / "active.json").exists()

    capture_parent(harness)
    rc, report = cli(harness, EVAL_SCRIPT, "--workspace", workspace)
    assert rc == 0 and report["passed"], report
    assert Path(harness["WORKER_STARTED"]).exists()
    rc, status = cli(harness, "delegate.py", "status", "--parent", SID)
    assert rc == 0 and status["active"] is None
    job, = status["delegations"]
    assert (job["job_id"], job["decision"], job["cleanup"]) == (
        report["worker"]["job_id"], "accepted", "complete")
    assert prior_lifecycle.read_bytes() == prior_before


def test_preflight_reports_inaccessible_store(harness):
    sessions = Path(harness["HOME"]) / ".claudna" / "sessions"
    sessions.mkdir(parents=True)
    (sessions / SID).mkdir()
    sessions.chmod(0)
    try:
        if os.access(sessions, os.X_OK):
            pytest.skip("this runner can search an inaccessible directory")
        rc, parent = cli(harness, "delegate.py", "preflight")
    finally:
        sessions.chmod(0o700)
    assert rc == 1 and parent["reason"] == "preflight_error", parent
    assert "Permission denied" in parent["error"]
    assert not Path(harness["WORKER_STARTED"]).exists()


def test_restored_terminal_payloads_do_not_disable_other_projects(harness, tmp_path):
    """A captured parent has none of the delegated jobs from a restored directory."""
    old = "00000000-0000-4000-8000-000000000002"
    capture_parent(harness, sid=old)
    capture_parent(harness)
    root = Path(harness["HOME"]) / ".claudna"
    parent = root / "sessions" / old
    directory = parent / "delegation"
    directory.mkdir()
    for index, result in enumerate([
        dict(phase="finished", outcome="completed", child_sid="old-child", exit_code=0, permission_denials=0),
        dict(phase="finished", outcome="cancelled", child_sid=None, exit_code=-9, permission_denials=0),
        dict(phase="recovered", outcome="incomplete", child_sid=None, exit_code=None,
             recovery_evidence="Operator checked the owned worker termination receipt."),
    ]):
        job = f"00000000-0000-4000-8000-00000000001{index}"
        state = dict(version=1, job_id=job, parent_sid=old, parent_provider="codex", provider="claude",
                     cwd="/old", base="0" * 40, coordination_cleared=True, **result)
        (directory / f"{job}.json").write_text(json.dumps(state))
    before = {p: p.read_bytes() for p in parent.rglob("*") if p.is_file()}
    for index in range(2):
        rc, report = cli(harness, EVAL_SCRIPT, "--workspace", tmp_path / f"owned-{index}")
        assert rc == 0 and report["passed"], report
        assert report["worker"]["cleanup"] == "complete" and report["settlement"]["verified"]
    rc, status = cli(harness, "delegate.py", "status", "--parent", SID)
    assert rc == 0 and status["active"] is None
    assert len({d["job_id"] for d in status["delegations"]}) == 2
    assert before == {p: p.read_bytes() for p in parent.rglob("*") if p.is_file()}
    rc, audit = cli(harness, "delegate.py", "reconcile", "--dry-run")
    assert rc == 0 and audit["outcome"] == "idle"
    assert sorted(d["category"] for d in audit["diagnostics"]) == [
        "missing_finished", "missing_finished", "operator_recovered"]
    assert "Operator checked" not in json.dumps(audit)


def test_preflight_reports_non_directory_store(harness):
    root = Path(harness["HOME"]) / ".claudna"
    root.write_text("invalid root", encoding="utf-8")
    rc, parent = cli(harness, "delegate.py", "preflight")
    assert rc == 1 and parent["reason"] == "preflight_error", parent
    assert "Not a directory" in parent["error"]


@pytest.mark.parametrize(("capture_state", "reason"), [
    ("artifact-only", "parent_not_captured"),
    ("corrupt", "parent_not_captured"),
    ("captured", "parent_provider_mismatch"),
])
def test_preflight_distinguishes_existing_non_parent_state(harness, capture_state, reason):
    session_dir = Path(harness["HOME"]) / ".claudna" / "sessions" / SID
    if capture_state == "captured":
        capture_parent(harness, "claude")
    else:
        session_dir.mkdir(parents=True)
        if capture_state == "corrupt":
            (session_dir / "lifecycle.jsonl").write_text("broken\n", encoding="utf-8")
        else:
            (session_dir / "handoff.md").write_text("fixture", encoding="utf-8")
    previous = {path: path.read_bytes() for path in session_dir.rglob("*") if path.is_file()}
    rc, parent = cli(harness, "delegate.py", "preflight")
    assert (rc, parent["outcome"], parent["reason"], parent["capture_state"]) == (
        1, "blocked", reason, capture_state)
    assert {path: path.read_bytes() for path in session_dir.rglob("*") if path.is_file()} == previous


@pytest.fixture
def grok(harness, tmp_path):
    files = tmp_path / "agent-store" / SID / "files"
    files.mkdir(parents=True)
    harness.pop("CODEX_THREAD_ID")
    harness.pop("CODEX_SESSION_ID")
    harness.update(CURSOR_AGENT="1", CURSOR_CONVERSATION_ID=SID, CURSOR_AGENT_STORE_FILES_DIR=str(files),
                   STATUS_CALLS=str(tmp_path / "login-checks"))
    return harness


@pytest.mark.parametrize(("missing", "signed_out", "pin", "available"), [
    ("", "", "", ["claude", "codex"]),
    ("", "", "codex", ["codex"]),
    ("", "", "claude", ["claude"]),
    ("codex", "", "", ["claude"]),
    ("claude", "", "", ["codex"]),
    ("", "codex", "", ["claude"]),
    ("", "claude", "", ["codex"]),
    ("", "codex", "codex", []),
    ("claude", "", "claude", []),
    ("claude", "codex", "", []),
])
def test_grok_routes_before_launch(grok, tmp_path, missing, signed_out, pin, available):
    if missing:
        (tmp_path / "bin" / missing).unlink()
    grok["SIGNED_OUT"] = signed_out
    args = ["--provider", pin] if pin else []
    rc, info = cli(grok, "delegate.py", "preflight", "--host", "grok-build", *args)
    assert rc == int(not available)
    assert info["available"] == available
    if available:
        assert info["outcome"] == "ready" and (info["parent_provider"], info["parent_sid"]) == ("grok-build", SID)
    else:
        assert info["reason"] == "no_available_worker" and info["unavailable"]
    calls = Path(grok["STATUS_CALLS"])
    assert (calls.read_text().splitlines() if calls.exists() else []) == [
        p for p in ("claude", "codex") if p != missing and (not pin or p == pin)]
    assert "private login" not in str(info)
    assert not (Path(grok["HOME"]) / ".claudna").exists()
    assert not Path(grok["WORKER_STARTED"]).exists()


@pytest.mark.parametrize("changes", [
    {"CURSOR_AGENT": ""}, {"CURSOR_CONVERSATION_ID": ""}, {"CURSOR_CONVERSATION_ID": "../escape"},
    {"CURSOR_CONVERSATION_ID": "00000000-0000-4000-8000-000000000002"},
    {"CURSOR_AGENT_STORE_FILES_DIR": ""}, {"CODEX_THREAD_ID": SID},
    {"CLAUDNA_SESSION_STORE": "0"}, {"CLAUDNA_SESSION_CHILD": "1"},
])
def test_grok_requires_native_evidence_before_worker_checks(grok, changes):
    grok.update(changes)
    rc, info = cli(grok, "delegate.py", "preflight", "--host", "grok-build")
    assert rc == 1 and info["outcome"] == "blocked" and info["reason"] != "preflight_error"
    assert not Path(grok["STATUS_CALLS"]).exists()
    assert not (Path(grok["HOME"]) / ".claudna").exists()


def test_grok_cannot_claim_another_provider(grok):
    capture_parent(grok, "claude")
    rc, info = cli(grok, "delegate.py", "preflight", "--host", "grok-build")
    assert rc == 1 and info["reason"] == "parent_provider_mismatch"
    assert not Path(grok["STATUS_CALLS"]).exists()
    rc, info = cli(grok, "delegate.py", "run", "--request", "-", payload=fixture_job(
        grok, Path(grok["HOME"]), "claude", "codex"))
    assert rc == 1 and info["outcome"] == "blocked" and not Path(grok["WORKER_STARTED"]).exists()


def test_grok_status_needs_no_worker_or_capture(grok):
    rc, info = cli(grok, "delegate.py", "status", "--host", "grok-build")
    assert rc == 0 and info == {"delegations": [], "active": None}
    assert not Path(grok["STATUS_CALLS"]).exists()
    assert not (Path(grok["HOME"]) / ".claudna").exists()


def test_grok_does_not_repair_or_replace_damaged_history(grok, tmp_path):
    directory = Path(grok["HOME"]) / ".claudna" / "sessions" / SID
    directory.mkdir(parents=True)
    log = directory / "lifecycle.jsonl"
    log.write_text("interrupted")
    payload = fixture_job(grok, tmp_path, "grok-build", "codex")
    rc, blocked = cli(grok, "delegate.py", "run", "--request", "-", payload=payload)
    assert rc == 1 and blocked["outcome"] == "blocked" and log.read_text() == "interrupted"
    assert not Path(grok["WORKER_STARTED"]).exists()


def test_grok_artifact_owner_survives_first_dispatch(grok, tmp_path):
    def allocate(sid=SID):
        return process(grok, [sys.executable, "-B", "-S", str(ROOT / "lib/claudna/session_store"),
                              "paths", "--host", "grok-build", "--session", sid, "--kind", "artifacts", "--create"])

    directory = Path(grok["HOME"]) / ".claudna" / "sessions" / SID
    assert allocate(SID[:-1] + "2").returncode != 0
    assert not directory.parent.exists()
    before = allocate()
    assert before.returncode == 0, before.stderr
    assert Path(before.stdout.strip()) == directory / "artifacts"
    assert not (directory / "lifecycle.jsonl").exists()
    payload = fixture_job(grok, tmp_path, "grok-build", "codex")
    rc, job = cli(grok, "delegate.py", "run", "--request", "-", payload=payload)
    assert rc == 0 and job["cleanup"] == "complete"
    after = allocate()
    assert after.returncode == 0 and after.stdout == before.stdout
    grok.pop("CURSOR_AGENT_STORE_FILES_DIR")
    assert allocate().returncode != 0


def test_codex_preflight_rejects_inherited_identity_in_grok(grok):
    capture_parent(grok)
    grok["CODEX_THREAD_ID"] = SID
    rc, info = cli(grok, "delegate.py", "preflight")
    assert rc == 1 and info["reason"] == "conflicting_native_identity"
    assert not Path(grok["STATUS_CALLS"]).exists()


def fixture_job(harness, tmp_path, parent, provider):
    workspace = tmp_path / "work"
    workspace.mkdir()
    result = process(harness, ["git", "-C", str(workspace), "init", "-q"])
    assert result.returncode == 0, result.stderr
    result = process(harness, ["git", "-C", str(workspace), "-c", "user.name=Test",
                              "-c", "user.email=test@example.invalid", "commit", "-qm", "baseline", "--allow-empty"])
    assert result.returncode == 0, result.stderr
    (workspace / "probe.txt").write_text("local fixture\n")
    return {
        "parent_sid": SID, "parent_provider": parent, "provider": provider, "cwd": str(workspace),
        "owned_paths": ["probe.txt"], "task": "Fixture consultation", "deadline_seconds": 5,
        "workspace_owned": True, "read_only": True,
    }


@pytest.mark.parametrize("case", ["stale", "conflicting", "missing", "wrong-host",
                                  "CLAUDE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "GROK_SESSION_ID"])
def test_launch_rechecks_current_codex_identity(harness, tmp_path, case):
    other = "00000000-0000-4000-8000-000000000002"
    capture_parent(harness)
    payload = fixture_job(harness, tmp_path, "codex", "claude")
    assert cli(harness, "delegate.py", "preflight")[1]["outcome"] == "ready"
    if case == "stale":
        capture_parent(harness, sid=other)
        harness.update(CODEX_THREAD_ID=other, CODEX_SESSION_ID=other)
    elif case == "conflicting":
        harness.update(CODEX_SESSION_ID=other)
    elif case == "missing":
        harness.pop("CODEX_THREAD_ID")
        harness.pop("CODEX_SESSION_ID")
    elif case == "wrong-host":
        capture_parent(claude_shell(harness, other), "claude", sid=other)
        payload.update(parent_provider="claude", parent_sid=other, provider="codex")
    else:
        harness[case] = other
        assert cli(harness, "delegate.py", "preflight") == (
            1, {"outcome": "blocked", "reason": "conflicting_native_identity"})
    rc, result = cli(harness, "delegate.py", "run", "--request", "-", payload=payload)
    assert rc == 1 and result["outcome"] == "blocked" and "identity" in result["error"], result
    assert not Path(harness["WORKER_STARTED"]).exists()
    sessions = Path(harness["HOME"]) / ".claudna/sessions"
    assert not list(sessions.glob("*/delegation/*.json"))
    assert not (sessions.parent / "delegation").exists()


@contextmanager
def running_worker(harness, payload, marker):
    """Wait for a real child of a separate launcher to reach its release barrier."""
    release = marker.with_suffix(".release")
    env = dict(harness, WORKER_STARTED=str(marker), RELEASE_WORKER=str(release),
               SANDBOX="read-only" if payload["read_only"] else "workspace-write")
    command = [sys.executable, "-B", "-S", str(ROOT / "scripts/delegate.py"), "run", "--request", "-"]
    with subprocess.Popen(command, env=env, cwd=harness["HOME"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as handle:
        try:
            handle.stdin.write(json.dumps(dict(payload, deadline_seconds=30)))
            handle.stdin.close()
            handle.stdin = None
            deadline = time.monotonic() + 12
            while not marker.exists() and handle.poll() is None and time.monotonic() < deadline:
                time.sleep(0.02)
            assert marker.exists(), handle.communicate(timeout=1)
            yield
        finally:
            release.touch()
            stdout, stderr = handle.communicate(timeout=8)
        assert handle.returncode == 0 and not stderr, (stdout, stderr)
        assert json.loads(stdout)["cleanup"] == "complete"


def test_prepare_does_not_write_inside_active_checkout(harness, tmp_path):
    harness = claude_shell(harness, SID)
    capture_parent(harness, "claude")
    req = fixture_job(harness, tmp_path, "claude", "codex")
    dest = tmp_path / "work-worktrees"
    assert process(harness, ["git", "-C", req["cwd"], "add", "probe.txt"]).returncode == 0
    assert process(harness, ["git", "clone", "-q", req["cwd"], str(dest)]).returncode == 0
    payload = dict(parent_sid=SID, parent_provider="claude", workspace_owned=True, cwd=req["cwd"],
                   count=1, untracked_paths=[])
    with running_worker(harness, dict(req, cwd=str(dest), read_only=False), tmp_path / "holder"):
        rc, result = cli(harness, "delegate.py", "prepare", "--request", "-", payload=payload, cwd=req["cwd"])
        assert rc == 1 and "destination" in result["error"]
        assert not list(dest.glob("delegate-*"))
        assert not (Path(req["cwd"]) / ".git/worktrees").exists()


def test_same_claude_parent_prepares_two_editors_from_dirty_linked_checkout(harness, tmp_path):
    harness = claude_shell(harness, SID)
    capture_parent(harness, "claude")
    req = fixture_job(harness, tmp_path, "claude", "codex")
    primary = Path(req["cwd"])
    caller = tmp_path / "caller linked"

    def git(root, *args):
        result = process(harness, ["git", "--no-optional-locks", "-C", str(root), *args])
        assert not result.returncode, result.stderr
        return result.stdout.strip()

    git(primary, "worktree", "add", "-b", "feature", str(caller))
    (caller / "probe.txt").write_text("base")
    (caller / "gone").write_text("remove")
    git(caller, "add", ".")
    git(caller, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", "caller")
    (caller / "probe.txt").write_text("index")
    (caller / "staged").write_text("added")
    git(caller, "add", ".")
    (caller / "probe.txt").write_text("caller")
    (caller / "gone").unlink()
    (caller / "new.txt").write_text("new")
    (caller / "private").write_text("excluded")
    index = Path(git(caller, "rev-parse", "--absolute-git-dir")) / "index"

    def snapshot():
        return (git(caller, "rev-parse", "HEAD"), git(caller, "symbolic-ref", "HEAD"), index.read_bytes(),
                git(caller, "show-ref"), {p.name: p.read_bytes() for p in caller.iterdir()})

    before = snapshot()
    payload = dict(parent_sid=SID, parent_provider="claude", workspace_owned=True, cwd=str(caller),
                   count=2, untracked_paths=["new.txt"])
    rc, wrong = cli(harness, "delegate.py", "prepare", "--request", "-", payload=payload, cwd=primary)
    assert rc == 1 and "calling checkout" in wrong["error"]
    rc, batch = cli(harness, "delegate.py", "prepare", "--request", "-", payload=payload, cwd=caller)
    assert rc == 0 and batch["outcome"] == "prepared", batch
    assert batch["head"] == before[0] != git(primary, "rev-parse", "HEAD")
    assert git(caller, "rev-parse", batch["base"] + "^") == before[0]
    one, two = batch["worktrees"]
    roots = [Path(item["root"]) for item in (one, two)]
    assert len(set(roots + [primary, caller])) == 4
    for tree in roots:
        assert git(tree, "rev-parse", "HEAD") == batch["base"] and not git(tree, "status", "--porcelain")
        assert (tree / "staged").read_text() == "added"
        assert not (tree / "gone").exists() and not (tree / "private").exists()
    edit = dict(req, cwd=str(caller), read_only=False)
    with running_worker(dict(harness, FIXTURE_EDIT="one"), dict(edit, prepared=one), tmp_path / "one"):
        with running_worker(dict(harness, FIXTURE_EDIT="two"), dict(edit, prepared=two), tmp_path / "two"):
            assert [(root / "probe.txt").read_text() for root in roots] == ["one", "two"]
            status = cli(harness, "delegate.py", "status", "--parent", SID)[1]
            assert len(status["active"]["jobs"]) == 2
            assert {p["parent_sid"] for p in status["active"]["jobs"]} == {SID}
            rc, conflict = cli(harness, "delegate.py", "run", "--request", "-", payload=dict(edit, prepared=one))
            assert rc == 1 and conflict["outcome"] == "busy"
            rc, conflict = cli(harness, "delegate.py", "prepare", "--request", "-",
                               payload=dict(payload, cwd=one["root"]), cwd=one["root"])
            assert rc == 1 and "active editor" in conflict["error"]
            rc, sibling = cli(harness, "delegate.py", "prepare", "--request", "-", payload=payload, cwd=caller)
            assert rc == 0 and sibling["base"] != before[0]
            assert snapshot() == before
    assert snapshot() == before
    assert all(git(root, "diff", "--name-only") == "probe.txt" for root in roots)
    assert cli(harness, "delegate.py", "reconcile")[1]["outcome"] == "idle"


def test_concurrent_cross_host_consults_and_independent_worktree_edits(harness, tmp_path):
    other = "00000000-0000-4000-8000-000000000002"
    capture_parent(harness)
    claude = claude_shell(harness, other)
    capture_parent(claude, "claude", sid=other)
    first = fixture_job(harness, tmp_path, "codex", "claude")
    work = Path(first["cwd"])
    assert process(harness, ["git", "-C", str(work), "add", "probe.txt"]).returncode == 0
    assert process(harness, ["git", "-C", str(work), "-c", "user.name=Test", "-c",
                             "user.email=test@example.invalid", "commit", "-qm", "track probe"]).returncode == 0
    alias = tmp_path / "alias"
    alias.symlink_to(work, target_is_directory=True)
    (work / "nested").mkdir()
    linked = tmp_path / "linked"
    assert process(harness, ["git", "-C", str(work), "worktree", "add", "-q", "--detach", str(linked)]).returncode == 0
    second = dict(first, parent_provider="claude", provider="codex", parent_sid=other, cwd=str(alias))
    edit = dict(second, read_only=False, cwd=str(linked))

    def conflict(payload):
        env = claude if payload["parent_provider"] == "claude" else harness
        rc, result = cli(env, "delegate.py", "run", "--request", "-", payload=payload)
        assert rc == 1 and result["outcome"] == "busy" and not result["job_id"], result
        assert result["coordination"]["category"] == "workspace_conflict"
        assert result["coordination"]["job_id"] and result["coordination"]["parent_sid"]
        assert not Path(harness["WORKER_STARTED"]).exists()

    with ExitStack() as stack:
        stack.enter_context(running_worker(harness, first, tmp_path / "reader1"))
        assert cli(harness, "delegate.py", "preflight")[1]["outcome"] == "ready"
        stack.enter_context(running_worker(claude, edit, tmp_path / "editor"))
        with running_worker(claude, second, tmp_path / "reader2"):
            status = cli(harness, "delegate.py", "status", "--parent", SID)[1]
            assert len({job["job_id"] for job in status["active"]["jobs"]}) == 3
            conflict(dict(edit, cwd=str(alias / "nested")))
            conflict(edit)
            conflict(dict(first, cwd=str(linked)))
            assert cli(harness, "delegate.py", "reconcile")[1]["outcome"] == "busy"
        conflict(dict(edit, cwd=str(work)))
        conflict(edit)
    assert cli(harness, "delegate.py", "reconcile")[1] == {"outcome": "idle"}
    for sid, count in ((SID, 1), (other, 2)):
        status = cli(harness, "delegate.py", "status", "--parent", sid)[1]
        assert status["active"] is None and len(status["delegations"]) == count
        for job in status["delegations"]:
            assert job["cleanup"] == "complete"
            assert cli(harness, "delegate.py", "settle", "--request", "-", payload={
                "parent_sid": sid, "job_id": job["job_id"], "decision": "accepted", "evidence": "Checked fixture",
            })[0] == 0


@pytest.mark.parametrize(("parent", "provider"), [("claude", "codex"), ("grok-build", "codex"), ("grok-build", "claude")])
def test_launcher_and_settlement(harness, tmp_path, parent, provider, request):
    if parent == "claude":
        harness = claude_shell(harness, SID)
        capture_parent(harness, parent)
    else:
        request.getfixturevalue("grok")
    payload = fixture_job(harness, tmp_path, parent, provider)
    rc, job = cli(harness, "delegate.py", "run", "--request", "-", payload=payload)
    assert rc == 0 and job["child_sid"] and job["cleanup"] == "complete", job
    rc, _ = cli(harness, "delegate.py", "settle", "--request", "-", payload={
        "parent_sid": SID, "job_id": job["job_id"], "decision": "accepted", "evidence": "Fixture completion observed",
    })
    assert rc == 0
    rc, status = cli(harness, "delegate.py", "status", "--parent", SID)
    assert rc == 0 and status["active"] is None
    saved, = status["delegations"]
    assert (saved["child_sid"], saved["decision"], saved["cleanup"]) == (job["child_sid"], "accepted", "complete")
    if parent == "grok-build":
        directory = Path(harness["HOME"]) / ".claudna" / "sessions" / SID
        snapshot = json.loads((directory / "session.json").read_text())
        assert snapshot["agent_cli"] == parent and snapshot["opened_by"] == "delegate"
        assert snapshot["transcript_path"] is None and not list(directory.glob("seg-*"))
        assert saved["provider"] == provider
        # Older launchers reject every Grok payload in their *.json scan, even after cleanup.
        assert not list((directory / "delegation").glob("*.json"))
        receipt = directory / "delegation" / (job["job_id"] + ".receipt")
        assert json.loads(receipt.read_text())["coordination_cleared"] is True
        rc, check = cli(harness, "delegate.py", "reconcile", "--dry-run")
        assert rc == 0 and check["outcome"] == "idle" and not check.get("diagnostics")
        # An interruption after pointer removal must leave the original payload recoverable.
        pending = receipt.rename(receipt.with_suffix(".json"))
        assert cli(harness, "delegate.py", "reconcile", "--dry-run")[1]["outcome"] == "idle"
        assert pending.exists()
        assert cli(harness, "delegate.py", "reconcile")[1]["outcome"] == "idle"
        assert receipt.exists() and not pending.exists()
        Path(harness["WORKER_STARTED"]).unlink()
        harness.pop("CURSOR_CONVERSATION_ID")
        rc, blocked = cli(harness, "delegate.py", "run", "--request", "-", payload=payload)
        assert rc == 1 and blocked["outcome"] == "blocked" and not Path(harness["WORKER_STARTED"]).exists()
        receipt.write_text("{}")
        assert cli(harness, "delegate.py", "reconcile", "--dry-run")[1]["category"] == "invalid_payload"


@pytest.mark.parametrize("override", [{"provider": "grok-build"}, {"parent_sid": "other"}, {}])
def test_grok_direct_run_respects_identity_and_pins(grok, tmp_path, override):
    payload = fixture_job(grok, tmp_path, "grok-build", "codex")
    grok["SIGNED_OUT"] = "codex"
    rc, blocked = cli(grok, "delegate.py", "run", "--request", "-", payload={**payload, **override})
    assert rc == 1 and blocked["outcome"] == "blocked"
    assert not Path(grok["WORKER_STARTED"]).exists()
    assert not (Path(grok["HOME"]) / ".claudna/sessions").exists()


@pytest.mark.parametrize("host", ["codex", "claude"])
@pytest.mark.parametrize("unavailable,pin,expected", [
    ("", None, "claude"), ("missing", None, "codex"), ("signed_out", None, "codex"),
    ("", "codex", "codex"), ("missing", "claude", None), ("both", None, None),
])
def test_simplify_selection_before_submission(harness, tmp_path, host, unavailable, pin, expected):
    if host == "claude":
        harness = claude_shell(harness, SID)
    capture_parent(harness, host)
    harness["STATUS_CALLS"] = str(tmp_path / "calls")
    if unavailable in ("missing", "both"):
        (tmp_path / "bin" / "claude").unlink()
    if unavailable == "both":
        (tmp_path / "bin" / "codex").unlink()
    if unavailable == "signed_out":
        harness["SIGNED_OUT"] = "claude"
    args = ["--provider", pin] if pin else []
    rc, info = cli(harness, "delegate.py", "preflight", "--simplify", "--host", host, *args)
    assert "private login details" not in str(info)
    assert rc == int(not expected)
    if expected:
        assert (info["parent_provider"], info["parent_sid"]) == (host, SID)
        assert info["provider"] == expected
        assert info["model"] == ("sonnet" if expected == "claude" else "gpt-6.2-sol")
    else:
        assert info["outcome"] == "blocked" and "provider" not in info
    assert not Path(harness["WORKER_STARTED"]).exists()


@pytest.mark.parametrize("mode", [
    "success", "no_edits", "same_claude", "claude_foreign", "grok", "sol", "same_codex", "sol_failure", "sol_no_start",
    "mnemonicPrefix", "noPrefix", "zero_context", "linked_policy", "shared_policy", "stale_parent", "oversized",
    "sol_no_result", "sol_wrong_model", "sol_foreign", "sol_parent", "denied", "private_denial", "failed_result",
    "missing_result", "no_assistant", "unavailable", "wrong_model", "staged_owned", "restore",
    "changed_model", "exit", "foreign", "invalid_session", "missing_event_sid", "no_result_sid", "nested_result",
    "after_result", "reinit", "background", "outside", "untracked", "staged_outside", "changed_head", "skip-worktree",
    "assume-unchanged", "cache", "large", "whitespace", "dirty", "unprepared", "wrong_pin", "partial", "legacy",
])
def test_simplify_returns_only_worker_changes(harness, tmp_path, mode, request):
    sol = mode.startswith("sol") or mode == "same_codex"
    provider = "codex" if sol else "claude"
    model = "gpt-6.2-sol" if sol else "sonnet"
    parent = "claude" if mode in ("same_claude", "claude_foreign", "sol", "stale_parent") else "codex"
    if mode == "same_claude":
        harness["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] = "1"
    if mode == "grok":
        request.getfixturevalue("grok")
        parent = "grok-build"
    else:
        if parent == "claude":
            harness = claude_shell(harness, SID)
        capture_parent(harness, parent)
    source = tmp_path / "source"
    source.mkdir()

    def git(root, *args):
        return subprocess.check_output(["git", "-C", str(root), *args], env=harness)

    git(source, "init", "-q")
    if mode in ("mnemonicPrefix", "noPrefix"):
        git(source, "config", "diff." + mode, "true")
    if mode == "zero_context":
        git(source, "config", "diff.context", "0")
    (source / ".git/info/exclude").write_text("__pycache__/\n")
    for name in ["owned.py", "outside", "gone"]:
        (source / name).write_text("original = True\n")
    git(source, "add", ".")
    commit = ("-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qm", "fixture")
    git(source, *commit)
    if mode == "restore":
        with (source / ".git/info/exclude").open("a") as exclude:
            exclude.write("gone\n")
    base = git(source, "rev-parse", "HEAD").decode().strip()
    caller = tmp_path / "linked caller"
    git(source, "worktree", "add", "-q", "--detach", str(caller), base)
    content = "edited = True\n" * (12000 if mode == "large" else 1)
    if mode == "whitespace":
        content = "edited = True  \r\n\r\n"
    (caller / "owned.py").write_bytes(content.encode())
    (caller / "gone").unlink()
    added = "a = 1\nnew = True\nb = 2\n" if mode == "zero_context" else "new = True\n"
    (caller / "added.py").write_text(added)
    if mode == "dirty":
        git(caller, "add", "-u")
        (caller / "owned.py").write_text("unstaged = True\n")
    else:
        git(caller, "add", ".")
        git(caller, *commit)
    (caller / "private").write_text("excluded")
    if mode in ("linked_policy", "shared_policy"):
        policy = "settings.local.json" if mode == "linked_policy" else "settings.json"
        (caller / ".claude").mkdir()
        (caller / ".claude" / policy).write_text('{"permissions":{"deny":["Read(PRIVATE-file)"]}}')
        with (source / ".git/info/exclude").open("a") as exclude:
            exclude.write(".claude/\n")
    index = Path(git(caller, "rev-parse", "--absolute-git-dir").decode().strip()) / "index"
    before = index.read_bytes(), git(caller, "rev-parse", "HEAD"), (caller / "owned.py").read_bytes()
    common = dict(parent_sid=SID, parent_provider=parent, workspace_owned=True, cwd=str(caller))
    if mode == "stale_parent":
        harness["STATUS_CALLS"] = str(tmp_path / "calls")
        rc, info = cli(harness, "delegate.py", "preflight", "--host", "claude", "--simplify")
        assert rc == 0 and info["parent_sid"] == SID, info
    rc, batch = cli(harness, "delegate.py", "prepare", "--request", "-", cwd=caller,
                    payload=dict(common, count=1, untracked_paths=["added.py"] if mode == "dirty" else []))
    assert rc == 0, batch
    prepared, = batch["worktrees"]
    work = Path(prepared["root"])
    head = batch["base"]
    diff_options = ["--src-prefix=a/", "--dst-prefix=b/", "--unified=3"]
    patch = git(caller, "diff", *diff_options, base + "..." + head)
    if mode == "large":
        assert len(patch) > 150_208
    worker = tmp_path / "bin" / provider
    worker.write_text(f"""#!{sys.executable}
import sys, os, json, hashlib, subprocess
from pathlib import Path
if sys.argv[1:] in (["auth", "status"], ["login", "status"]):
    sys.exit(0)
Path(os.environ["WORKER_STARTED"]).touch()
assert os.getcwd() == {str(work)!r}
assert not Path("private").exists()
assert sys.argv[sys.argv.index("--model") + 1] == {model!r}
prompt = sys.stdin.read()
for args in ([], ['HEAD']):
    patch = subprocess.check_output(['git','diff',*{diff_options!r},*args])
    assert hashlib.sha256(patch).hexdigest() == {hashlib.sha256(patch).hexdigest()!r}
assert not subprocess.check_output(['git', 'diff', '{head}'])
mode = {mode!r}
if mode != "no_edits":
    Path('added.py').write_text({added.replace("True", "False")!r} if mode == "zero_context" else "new = False")
if mode == "restore":
    Path("gone").write_text("restored")
if mode == "staged_owned":
    subprocess.run(["git", "add", "added.py"], check=True)
if mode == "cache":
    # Apple's Python redirects its default bytecode cache outside the checkout.
    import py_compile
    py_compile.compile("added.py", cfile="__pycache__/added.pyc", doraise=True)
    assert Path("__pycache__/added.pyc").is_file()
if mode == "untracked":
    Path("unowned").touch()
if mode in ("outside", "staged_outside", "skip-worktree", "assume-unchanged"):
    if mode in ("skip-worktree", "assume-unchanged"):
        subprocess.run(["git", "update-index", "--" + mode, "outside"], check=True)
    Path("outside").write_text("changed")
    if mode == "staged_outside":
        subprocess.run(["git", "add", "outside"], check=True)
if mode == "changed_head":
    subprocess.run(["git", "update-ref", "HEAD", "{head}"], check=True)
def emit(**event):
    print(json.dumps(event))
if {sol!r}:
    assert "--sandbox" in sys.argv and "workspace-write" in sys.argv and "--json" in sys.argv
    assert '/simplify' not in prompt and 'Simplify' in prompt
    assert 'git diff --' not in prompt and 'Bash' not in prompt and 'preserve behavior' in prompt
    if mode != "sol_no_start":
        emit(type="thread.started", thread_id="{SID}" if mode == "sol_parent" else "native-test")
    if mode == "sol_wrong_model":
        emit(type="turn.started", model="wrong")
    if mode == "sol_foreign":
        emit(type="turn.started", thread_id="different")
    emit(type="item.completed", item=dict(type="agent_message", text="done"))
    if mode != "sol_no_result":
        if mode == "sol_failure":
            emit(type="turn.failed", error=dict(message="PRIVATE-error"))
        else:
            emit(type="turn.completed")
else:
    assert sys.argv[-1] == "/simplify" and prompt == ""
    assert "preserve behavior" not in str(sys.argv) and "added.py" not in str(sys.argv)
    assert "--verbose" in sys.argv and "stream-json" in sys.argv and "--settings" not in sys.argv
    assert sys.argv[sys.argv.index("--permission-prompts")+1] == "none"
    assert os.environ.get("CLAUDE_CODE_DISABLE_BACKGROUND_TASKS") == ("1" if mode=="same_claude" else None)
    sid = "native-test"
    if mode in ("same_claude", "claude_foreign"):
        import uuid
        sid = sys.argv[sys.argv.index("--session-id") + 1] if "--session-id" in sys.argv else os.environ["CLAUDE_SESSION_ID"]
        if mode == "claude_foreign":
            sid = str(uuid.uuid4())
        elif "--session-id" in sys.argv:
            assert uuid.UUID(sid).version == 4 and sid != os.environ["CLAUDE_SESSION_ID"]
    model = "other" if mode == "wrong_model" else "claude-sonnet-fixture"
    init = dict(type="system", subtype="init", session_id=sid, model=model,
                slash_commands=[] if mode == "unavailable" else ["simplify"])
    emit(**init)
    if mode == "oversized":
        emit(type="system", session_id=sid, data="PRIVATE-payload" * 80000)
    # Native tools, including an Agent before any Bash result, belong to Claude.
    if mode != "no_assistant":
        emit(type="assistant", session_id=None if mode=="missing_event_sid" else sid,
             message=dict(model="other" if mode=="changed_model" else model, content=[dict(type="tool_use",name="Agent")]))
    for i in range(6):
        emit(type="system", subtype="task_started", session_id=sid, task_id="task")
    emit(type="assistant", parent_tool_use_id="child", session_id=sid, message=dict(content=[]))
    if mode == "reinit":
        emit(**dict(init, model="claude-sonnet-different"))
    if mode == "background":
        emit(**init)
        emit(type="result", session_id=sid, subtype="success", is_error=False, result="early", permission_denials=[])
        emit(**init)
    if mode != "missing_result":
        denial = dict(tool_name="Agent" if mode=="denied" else "mcp__PRIVATE-tool", tool_input="PRIVATE-input")
        emit(type="result", session_id=dict(foreign="other",invalid_session="PRIVATE-/bad",no_result_sid=None).get(mode,sid),
             subtype="success", is_error=mode=="failed_result", result="done",
             permission_denials=[denial] if mode in ("denied","private_denial") else [],
             parent_tool_use_id="child" if mode=="nested_result" else None)
    if mode == "after_result":
        emit(**init)
    if mode in ("denied", "failed_result", "background"):
        emit(type="result", session_id=sid, subtype="success", is_error=False, result="final", permission_denials=[])
sys.exit(int(mode=="exit"))
""")
    payload = dict(common, provider=provider, model=model, owned_paths=["owned.py", "gone", "added.py"],
                   prepared=prepared, read_only=False, task="preserve behavior", simplify=dict(base=base, head=head))
    if mode == "unprepared":
        del payload["prepared"]
        payload["cwd"] = str(work)
    if mode == "wrong_pin":
        payload["model"] = "gpt-6.2-sol"
    if mode == "legacy":
        payload["native_simplify"] = payload.pop("simplify")
    if mode == "partial":
        # Simulate a truncated local patch even though the pinned range and paths are correct.
        shim = tmp_path / "bin/git"
        shim.write_text(f"""#!{sys.executable}
import os, sys, subprocess
os.environ["PATH"] = os.environ["PATH"].split(os.pathsep, 1)[1]
args = sys.argv[1:]
if "diff" in args and all(arg.startswith("-") for arg in args[args.index("diff") + 1:]):
    sys.stdout.buffer.write(subprocess.check_output(["git", *args])[:-30])
else:
    os.execvp("git", ["git", *args])
""")
        shim.chmod(0o700)
    if mode == "stale_parent":
        harness["CLAUDE_SESSION_ID"] = "another-native-session"
    rc, report = cli(harness, "delegate.py", "run", "--request", "-", payload=payload, cwd=caller)
    assert before == (index.read_bytes(), git(caller, "rev-parse", "HEAD"), (caller / "owned.py").read_bytes())
    assert (caller / "added.py").read_text() == added
    assert "PRIVATE-" not in str(report) and "diff --git" not in str(report)
    if mode in ("unprepared", "wrong_pin", "partial", "legacy", "linked_policy", "shared_policy", "stale_parent"):
        assert rc == 1 and report["outcome"] == "blocked" and not Path(harness["WORKER_STARTED"]).exists()
        if mode == "partial":
            assert "exact local changes" in report["error"]
            assert git(work, "rev-parse", "HEAD").decode().strip() == head
            assert not git(work, "status", "--porcelain")
        if mode in ("linked_policy", "shared_policy"):
            assert policy in report["error"]
        if mode == "legacy":
            assert "prepare" in report["error"]
        return
    assert report["cleanup"] == "complete", report
    if mode in ("success", "no_edits", "same_claude", "sol", "same_codex", "grok", "large", "cache", "dirty",
                "whitespace", "restore", "background", "mnemonicPrefix", "noPrefix", "zero_context"):
        assert rc == 0 and report["outcome"] == "completed", report
        if mode == "background":
            assert report["summary"] == "final"
        receipt = report["simplify"]
        assert receipt["procedure"] == ("codex_cleanup" if sol else "claude_simplify")
        assert receipt["requested_model"] == model
        assert receipt.get("model") == (None if sol else "claude-sonnet-fixture")
        assert receipt["base"] == base and receipt["head"] == head
        assert git(work, "rev-parse", "HEAD").decode().strip() == head
        assert receipt["ignored_files"] == int(mode == "cache")
        assert receipt["diff_sha256"] == hashlib.sha256(patch).hexdigest()
        edits = git(work, "diff", *diff_options, "--binary", "--no-ext-diff", "--no-textconv", "--no-color", head)
        assert receipt["edits_sha256"] == hashlib.sha256(edits).hexdigest()
        assert git(work, "diff", *diff_options, "--binary") == edits
        expected = [] if mode == "no_edits" else ["added.py"]
        if mode == "restore":
            expected.append("gone")
        assert receipt["changed_paths"] == expected
        if mode != "no_edits":
            subprocess.run(["git", "apply", "--check"], cwd=caller, env=harness, input=edits, check=True)
            assert b"new = False" in edits and b"__pycache__" not in edits
        folder = Path(harness["HOME"]) / ".claudna" / "sessions" / SID / "delegation"
        record = folder / (report["job_id"] + ".simplify")
        assert json.loads(record.read_text())["coordination_cleared"] is True
        if mode == "same_codex":
            # Recover an interrupted terminal rename without relaunching the worker.
            record.rename(record.with_suffix(".json"))
            check = cli(harness, "delegate.py", "reconcile", "--dry-run")[1]
            assert check["diagnostics"][0]["category"] == "receipt_pending"
            cli(harness, "delegate.py", "reconcile")
            assert record.exists()
        decision = dict(parent_sid=SID, job_id=report["job_id"], decision="accepted", evidence="Checked fixture")
        assert cli(harness, "delegate.py", "settle", "--request", "-", payload=decision)[0] == 0
        assert cli(harness, "delegate.py", "reconcile")[1]["outcome"] == "idle"
    else:
        assert rc == 1 and report["outcome"] != "completed" and "simplify" not in report
        if mode in ("sol_parent", "claude_foreign"):
            assert report["child_sid"] is None
        if mode == "sol_failure":
            assert "worker reported failure" in report["summary"]
        if mode == "missing_result":
            assert "missing completion" in report["summary"]
        if mode == "oversized":
            assert "event exceeds" in report["summary"]
        if mode in ("outside", "staged_outside", "untracked", "changed_head", "skip-worktree", "assume-unchanged"):
            assert "workspace" in report["summary"]
        if mode in ("denied", "private_denial"):
            assert report["permission_denials"] == [{"tool_name": "Agent" if mode == "denied" else "unknown tool"}]
