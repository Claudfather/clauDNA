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


@pytest.mark.parametrize("mode", [
    "success", "grok_success", "native_events", "large_diff", "multiline", "incident_size",
    "foreground", "reinit", "model_preview", "no_content", "at_limit", "over_limit",
    "blank_context", "trailing_space", "crlf", "trimmed_context", "wrong_head_marker",
    "generic", "unavailable", "wrong_model", "changed_model", "exit", "missing_result", "failed_result",
    "denied", "private_denial", "foreign", "invalid_session", "no_result_sid", "missing_event_sid",
    "nested_result", "after_result", "no_calls", "other_command", "unrelated_result", "child_only",
    "child_result", "duplicate_result", "failed_read", "interrupted", "empty", "whitespace", "other_diff",
    "large_preview", "altered", "incident_truncated", "early_edit", "early_bash", "outside", "untracked",
    "changed_head", "ignored", "assume-unchanged", "skip-worktree",
])
def test_native_simplify_verifies_coordinator_and_owned_range(harness, tmp_path, mode, request):
    parent = "codex"
    if mode == "grok_success":
        request.getfixturevalue("grok")
        parent, mode = "grok-build", "success"
    else:
        capture_parent(harness)
    work = tmp_path / "source"
    work.mkdir()

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=work, env=harness).decode().removesuffix("\n")

    git("init", "-q")
    (work / ".git/info/exclude").write_text(".env.local\n")
    (work / "outside.txt").write_text("unchanged")
    git("add", "outside.txt")
    refs = []
    large = mode in ("large_diff", "large_preview", "at_limit", "over_limit")
    multiline = mode in ("multiline", "altered")
    incident = mode in ("incident_size", "incident_truncated")
    paths = ["owned.txt", "other.txt", "third.txt"] if multiline else ["owned.txt"]
    for value in ["first", "second"]:
        body = (value + "\n") * (3400 if large else 1)
        if mode in ("at_limit", "over_limit"):
            # The Git header, signs and line endings add 113 bytes to two one-line files.
            body = value[0] * (63_943 + (value == "second" or mode == "over_limit")) + "\n"
        if mode in ("blank_context", "trimmed_context", "wrong_head_marker"):
            body += "same context\n\n"
        if mode == "trailing_space":
            body += "same context  \n"
        if mode == "crlf":
            body = body.replace("\n", "\r\n")
        if incident:
            body = "start\n" + "".join(f"{i:03} {value}".ljust(40 if i < 245 else 39, ".") + "\n"
                                       for i in range(298))
        if multiline:
            rows = [fr'item[{i:02}] = "{value} path C:\\db\\source with \"quotes\""' for i in range(39)]
            body = "\ndata\n" + "\n".join(rows) + "\nend\n"
        for path in paths:
            (work / path).write_text(body)
        git("add", *paths)
        git("-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qm", value)
        refs.append(git("rev-parse", "HEAD"))
    base, head = refs
    source = work
    git("worktree", "add", "-q", "--detach", str(tmp_path / "slice"), head)
    (source / "owned.txt").write_text("unrelated parent work")
    work = tmp_path / "slice"
    patch = git("diff", f"{base}...{head}")
    if mode in ("at_limit", "over_limit"):
        assert len(patch.encode()) + 1 == 128_000 + (mode == "over_limit")
    if multiline:
        assert len(patch.splitlines()) == 258 and len(patch.encode()) + 1 == 13_605
        assert patch.replace("\n \n", "\n\n", 1) != patch
    if incident:
        assert len(patch.splitlines()) == 602 and len(patch.encode()) + 1 == 25_050

    def call(name, ident, **fields):
        tool = {"type": "tool_use", "name": name, "id": ident, "input": fields}
        return {"type": "assistant", "message": {"model": "claude-sonnet-5-5", "content": [tool]}}

    command = f"git diff --no-ext-diff --no-textconv --no-color {base}...{head}"
    expected = patch
    if mode in ("blank_context", "trailing_space", "crlf", "trimmed_context", "wrong_head_marker"):
        assert patch[-1].isspace()
        command += " && git rev-parse HEAD"
        expected = (patch.rstrip() if mode == "trimmed_context" else patch) + "\n"
        expected += base if mode == "wrong_head_marker" else head
    init = {"type": "system", "subtype": "init", "model": "claude-sonnet-5-5",
            "slash_commands": [] if mode == "unavailable" else ["simplify"]}
    read = call("Bash", "diff", command="git status" if mode == "other_command" else command)
    stdout = {"empty": "", "other_diff": patch + "extra", "whitespace": patch + " ", "large_preview": patch[:2000],
              "incident_truncated": patch[:-1], "altered": patch.replace("\n \n", "\n\n", 1)}.get(mode, expected)
    result = {"type": "tool_result", "tool_use_id": "other" if mode == "unrelated_result" else "diff",
              "is_error": mode == "failed_read", "content": stdout}
    if mode == "model_preview":
        result["content"] = "<persisted-output>PRIVATE-preview</persisted-output>"
    if mode == "no_content":
        del result["content"]
    reply = {"type": "user", "tool_use_result": {"stdout": stdout, "interrupted": mode == "interrupted"},
             "message": {"content": [result]}}
    child = {"parent_tool_use_id": "PRIVATE-agent", "agent_id": "PRIVATE-task"}
    records = [init, read, reply]
    if mode == "reinit":
        records.append(init)
    if mode == "native_events":
        # Claude owns task ordering, search commands and auto-mode report delivery.
        start = {"type": "system", "subtype": "task_started", "task_id": child["agent_id"],
                 "tool_use_id": child["parent_tool_use_id"]}
        records.extend([start, call("Agent", "PRIVATE-agent", prompt="PRIVATE-prompt"), start,
                        dict(call("Bash", "PRIVATE-read", command=command), **child),
                        {"type": "user", **child, "message": {"content": [
                            {"type": "tool_result", "tool_use_id": "PRIVATE-read", "content": patch}]}},
                        dict(call("Bash", "PRIVATE-id", command="git status --short"), **child),
                        dict(call("SubagentHandback", "PRIVATE-report", message="PRIVATE-text"), **child)])
    if mode == "child_only":
        read.update(child)
    if mode in ("child_only", "child_result"):
        reply.update(child)
    if mode == "duplicate_result":
        records.append(reply)
    if mode == "no_calls":
        read["message"]["content"] = []
    if mode == "wrong_model":
        read["message"]["model"] = "another-model"
    if mode == "changed_model":
        records.append({"type": "assistant", "message": {"model": "another-model", "content": []}})
    if mode == "early_bash":
        records.insert(2, call("Bash", "change", command="PRIVATE-command"))
    if mode in ("early_edit", "multiline"):
        records.insert(2 if mode == "early_edit" else 3, call("Edit", "change", file_path="owned.txt"))
    if mode == "generic":
        records.clear()
    denial = {"tool_name": "mcp__PRIVATE-name" if mode == "private_denial" else "Agent",
              "tool_input": {"prompt": patch}}
    if mode != "missing_result":
        records.append({"type": "result", "subtype": "success", "is_error": mode == "failed_result",
                        "result": "All done", "permission_denials": [denial] if mode in ("denied", "private_denial") else []})
    if mode == "nested_result":
        records[-1].update(child)
    if mode == "after_result":
        records.append(init)
    for item in records:
        item["session_id"] = "native-test"
    if mode == "no_result_sid":
        del records[-1]["session_id"]
    if mode == "missing_event_sid":
        del records[-2]["session_id"]
    if mode in ("foreign", "invalid_session"):
        records[-2]["session_id"] = "PRIVATE-invalid/session" if mode == "invalid_session" else "different"
    binary = Path(harness["PATH"].split(os.pathsep)[0]) / "claude"
    binary.write_text(f"""#!{sys.executable}
import os
import sys
if sys.argv[1:] == ["auth", "status"]:
    sys.exit(0)
if {mode == 'over_limit'}:
    open(os.environ["WORKER_STARTED"], "w").close()
if {mode == 'foreground'}:
    assert os.environ["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "1"
prompt = sys.stdin.read()
assert prompt.startswith('/simplify ') and 'No subagents' not in prompt
assert {command!r} in prompt and 'owned.txt' in prompt
assert '--append-subagent-system-prompt' not in sys.argv and '--allowedTools' not in sys.argv
assert 'stream-json' in sys.argv and '--verbose' in sys.argv and 'sonnet' in sys.argv
if {large}:
    import json
    window = json.loads(sys.argv[sys.argv.index('--settings') + 1])['bashOutputMaxChars']
    assert 30000 < {len(patch.encode()) + 1} <= window <= 128000
else:
    assert '--settings' not in sys.argv
assert sys.argv[sys.argv.index('--permission-prompts') + 1] == 'none'
from pathlib import Path
import subprocess
mode = {mode!r}
if mode in ('multiline', 'early_edit'):
    Path('owned.txt').write_text('worker edit')
if mode in ('outside', 'assume-unchanged', 'skip-worktree'):
    if mode != 'outside':
        subprocess.run(['git', 'update-index', '--' + mode, 'outside.txt'], check=True)
    Path('outside.txt').write_text('worker edit')
    if mode == 'outside':
        subprocess.run(['git', 'add', 'outside.txt'], check=True)
if mode in ('ignored', 'untracked'):
    Path('.env.local' if mode == 'ignored' else 'new.txt').write_text('worker edit')
if mode == 'changed_head':
    subprocess.run(['git', 'checkout', '-q', '{base}'], check=True)
print({chr(10).join(map(json.dumps, records))!r})
sys.exit({int(mode == 'exit')})
""")
    payload = dict(parent_sid=SID, parent_provider=parent, provider="claude", cwd=str(work),
                   owned_paths=paths, task="Preserve output", workspace_owned=True, model="sonnet",
                   native_simplify={"base": base, "head": head})
    rc, report = cli(harness, "delegate.py", "run", "--request", "-", payload=payload)
    if mode == "over_limit":
        assert not Path(harness["WORKER_STARTED"]).exists()
        assert rc == 1 and report["outcome"] == "blocked" and "job_id" not in report
        assert "128000" in report["error"] and "smaller" in report["error"]
        return
    assert report["cleanup"] == "complete"
    assert (source / "owned.txt").read_text() == "unrelated parent work"
    assert "diff --git" not in json.dumps(report)
    assert "PRIVATE-" not in json.dumps(report)
    if mode in ("success", "native_events", "large_diff", "multiline", "incident_size", "foreground", "at_limit",
                "blank_context", "trailing_space", "crlf"):
        assert rc == 0 and report["outcome"] == "completed", report
        assert report["native_simplify"] == {
            "base": base, "head": head, "model": "claude-sonnet-5-5", "coordinator_input": "full_patch",
            "diff_sha256": hashlib.sha256(patch.encode()).hexdigest(),
        }
        if mode == "multiline":
            assert (work / "owned.txt").read_text() == "worker edit"
            _, status = cli(harness, "delegate.py", "status", "--parent", SID)
            assert "decision" not in status["delegations"][0]
            assert cli(harness, "delegate.py", "settle", "--request", "-", payload={
                "parent_sid": SID, "job_id": report["job_id"], "decision": "accepted", "evidence": "Checked fixture",
            })[0] == 0
    else:
        assert rc == 1 and report["outcome"] != "completed" and "native_simplify" not in report
        if mode in ("large_preview", "other_diff", "altered", "incident_truncated", "interrupted", "failed_read"):
            assert "pinned diff not verified" in report["summary"]
        if mode in ("model_preview", "no_content", "trimmed_context", "wrong_head_marker"):
            assert "pinned diff not verified" in report["summary"]
        if mode == "reinit":
            assert "repeated" in report["summary"]
        if mode == "denied":
            assert report["permission_denials"] == [{"tool_name": "Agent"}]
        if mode == "private_denial":
            assert report["permission_denials"] == [{"tool_name": "unknown tool"}]
        if mode in ("early_edit", "early_bash", "other_command"):
            assert report["exit_code"] == 0 and "pinned Git diff" in report["summary"]
        if mode == "early_edit":
            assert (work / "owned.txt").read_text() == "worker edit"
        if mode in ("outside", "untracked", "changed_head", "ignored", "assume-unchanged", "skip-worktree"):
            assert report["exit_code"] == 0 and "workspace" in report["summary"]
