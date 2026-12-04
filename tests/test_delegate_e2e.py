"""Exercise the packaged hooks and public Delegate commands with fixture native executables."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures"
SID = "00000000-0000-4000-8000-000000000001"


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
import sys
import time
from pathlib import Path

provider = Path(sys.argv[0]).name
assert os.environ["CLAUDNA_SESSION_CHILD"] == "1"
assert "Bounded task. Own only: probe.txt." in sys.stdin.read()
Path(os.environ["WORKER_STARTED"]).touch()
if os.environ.get("FIXTURE_MODE") == "timeout":
    time.sleep(30)
records = json.loads((Path(os.environ["FIXTURE_ROOT"]) / "delegation" / (provider + ".json")).read_text())["records"]
if provider == "claude":
    assert sys.argv[1:] == ["--print", "--output-format", "json", "--permission-prompts", "none",
                            "--tools", "Read,Glob,Grep"]
    records[-1]["result"] = ("wrong answer" if os.environ.get("FIXTURE_MODE") == "wrong-answer"
                             else Path("probe.txt").read_text().strip())
else:
    assert sys.argv[1:] == ["exec", "--sandbox", "read-only", "--json", "-"]
for record in records:
    print(json.dumps(record), flush=True)
""", encoding="utf-8")
        shim.chmod(0o700)
    return env


def process(harness, command, *, payload=None):
    return subprocess.run(
        command, input=json.dumps(payload) if payload is not None else "", cwd=harness["HOME"],
        env=harness, capture_output=True, text=True, timeout=25,
    )


def cli(harness, script, *args, payload=None):
    result = process(harness, [sys.executable, "-B", "-S", str(ROOT / "scripts" / script), *map(str, args)],
                     payload=payload)
    assert result.stderr == ""
    assert result.stdout, result
    return result.returncode, json.loads(result.stdout)


def capture_parent(harness, provider="codex"):
    startup = next((FIXTURES / "codex").glob("sessionstart-startup-*.json"))
    payload = json.loads(startup.read_text())
    transcript = Path(harness["HOME"]) / "rollout.jsonl"
    transcript.touch()
    payload.update(cwd=harness["HOME"], transcript_path=str(transcript))
    if provider == "codex":
        hooks = json.loads((ROOT / "plugin-hooks/codex-hooks.json").read_text())
        command = hooks["hooks"]["SessionStart"][0]["hooks"][0]["command"]
        argv = shlex.split(command.replace("${PLUGIN_ROOT}", harness["PLUGIN_ROOT"]))
    else:
        argv = [str(ROOT / "plugin-hooks/session-store.sh"), "SessionStart"]
    result = process(harness, argv, payload=payload)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.parametrize(("mode", "outcome", "decision"), [
    ("", "completed", "accepted"),
    ("wrong-answer", "completed", "rejected"),
    ("timeout", "timeout", "rejected"),
])
def test_codex_to_claude_eval(harness, tmp_path, mode, outcome, decision):
    capture_parent(harness)
    harness["FIXTURE_MODE"] = mode
    workspace = tmp_path / "owned workspace"
    rc, report = cli(harness, "harness/delegate.py", "--workspace", workspace, "--deadline",
                     1 if mode == "timeout" else 8)
    assert rc == (0 if decision == "accepted" else 1), report
    assert report["parent"] == {"outcome": "ready", "parent_provider": "codex"}
    assert report["worker"]["outcome"] == outcome
    assert report["checks"] == {"exact_answer": decision == "accepted", "workspace_unchanged": True,
                                "permission_denials": 0 if mode == "timeout" else 1}
    assert report["settlement"] == {"requested": decision, "exit_code": 0, "verified": True}
    assert Path(harness["WORKER_STARTED"]).exists()
    _, status = cli(harness, "delegate.py", "status", "--parent", SID)
    assert status["active"] is None
    job, = status["delegations"]
    assert (job["outcome"], job["decision"], job["cleanup"]) == (outcome, decision, "complete")
    state = Path(harness["HOME"]) / ".claudna"
    payload_path = state / "sessions" / SID / "delegation" / f"{job['job_id']}.json"
    assert json.loads(payload_path.read_text())["coordination_cleared"] is True
    if job["child_sid"]:
        assert job["native_only"] is True
        assert not (state / "sessions" / job["child_sid"]).exists()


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
    rc, report = cli(harness, "harness/delegate.py", "--workspace", workspace)
    assert rc == 1 and report["parent"]["outcome"] == "blocked"
    assert report["parent"]["reason"] == reason
    if reason == "parent_not_captured":
        assert report["parent"]["capture_state"] == "absent"
    assert not workspace.exists()
    assert not Path(harness["WORKER_STARTED"]).exists()
    assert not (Path(harness["HOME"]) / ".claudna").exists()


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


def test_claude_to_codex_launcher_and_settlement(harness, tmp_path):
    capture_parent(harness, "claude")
    workspace = tmp_path / "work"
    workspace.mkdir()
    result = process(harness, ["git", "-C", str(workspace), "init", "-q"])
    assert result.returncode == 0, result.stderr
    result = process(harness, ["git", "-C", str(workspace), "-c", "user.name=Test",
                              "-c", "user.email=test@example.invalid", "commit", "-qm", "baseline", "--allow-empty"])
    assert result.returncode == 0, result.stderr
    rc, job = cli(harness, "delegate.py", "run", "--request", "-", payload={
        "parent_sid": SID, "parent_provider": "claude", "provider": "codex", "cwd": str(workspace),
        "owned_paths": ["probe.txt"], "task": "Fixture consultation", "deadline_seconds": 5,
        "workspace_owned": True, "read_only": True,
    })
    assert rc == 0 and job["child_sid"] and job["cleanup"] == "complete", job
    rc, _ = cli(harness, "delegate.py", "settle", "--request", "-", payload={
        "parent_sid": SID, "job_id": job["job_id"], "decision": "accepted", "evidence": "Fixture completion observed",
    })
    assert rc == 0
    rc, status = cli(harness, "delegate.py", "status", "--parent", SID)
    assert rc == 0 and status["active"] is None
    saved, = status["delegations"]
    assert (saved["child_sid"], saved["decision"], saved["cleanup"]) == (job["child_sid"], "accepted", "complete")
