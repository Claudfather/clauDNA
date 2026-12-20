"""Run one native Codex-to-Claude Delegate consult in a disposable Git workspace."""
from __future__ import annotations

import argparse
import json
import os
import secrets
import signal
import subprocess
import sys
from pathlib import Path

DELEGATE = Path(__file__).resolve().parents[1] / "delegate.py"


def wait_for_delegate(command: list[str], data: str, env: dict[str, str]) -> tuple[int, str]:
    launcher = None
    pending_signal = None

    def forward(signum, _frame):
        nonlocal pending_signal
        if launcher is None:
            pending_signal = signum
        else:
            launcher.send_signal(signum)

    previous = {sig: signal.signal(sig, forward) for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        if pending_signal is not None:
            raise InterruptedError("Delegate launch interrupted")
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, env=env, start_new_session=True) as launcher:
            if pending_signal is not None:
                launcher.send_signal(pending_signal)
            stdout, _ = launcher.communicate(data)
            return launcher.returncode, stdout
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def delegate(verb: str, *args: str, env: dict[str, str], request: dict | None = None) -> tuple[int, dict]:
    command = [sys.executable, "-B", "-S", str(DELEGATE), verb, *args]
    if request is not None:
        command += ["--request", "-"]
    data = json.dumps(request) if request is not None else ""
    if verb == "run":
        status, stdout = wait_for_delegate(command, data, env)
        return status, json.loads(stdout)
    result = subprocess.run(command, input=data, capture_output=True, text=True, env=env, timeout=20)
    return result.returncode, json.loads(result.stdout)


def git(workspace: Path, env: dict[str, str], *args: str) -> str:
    result = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
                            cwd=workspace, check=True, capture_output=True, text=True, env=env, timeout=10)
    return result.stdout.removesuffix("\n")


def job_released(active: object, job_id: str) -> bool:
    """Check both the legacy single pointer and the concurrent job index."""
    if active is None:
        return True
    if not isinstance(active, dict):
        return False
    jobs = active.get("jobs") if active.get("version") == 2 else [active]
    return isinstance(jobs, list) and bool(jobs) and all(
        isinstance(job, dict) and isinstance(job.get("job_id"), str) and job["job_id"] not in ("", job_id)
        for job in jobs
    )


def evaluate(workspace: Path, deadline_seconds: int, model: str | None, report: dict) -> bool:
    env = os.environ.copy()
    status, parent = delegate("preflight", env=env)
    report["parent"] = {key: value for key, value in parent.items() if key != "parent_sid"}
    if status != 0 or parent["outcome"] != "ready":
        return False

    workspace.mkdir(mode=0o700)
    report["workspace"] = str(workspace)
    value = "claudna-eval-" + secrets.token_hex(8)
    (workspace / "probe.txt").write_text(value + "\n", encoding="utf-8")
    # Fixture Git must stay in the disposable repository even when started from a Git hook.
    git_env = {key: value for key, value in env.items() if not key.startswith("GIT_")}
    git_env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    git(workspace, git_env, "init", "-q", "--template=")
    if (Path(git(workspace, git_env, "rev-parse", "--show-toplevel")) != workspace.resolve()
            or Path(git(workspace, git_env, "rev-parse", "--absolute-git-dir")) != workspace.resolve() / ".git"):
        raise ValueError("Git did not resolve to the disposable workspace")
    git(workspace, git_env, "add", "--", "probe.txt")
    git(workspace, git_env, "-c", "user.name=Delegate Eval", "-c", "user.email=delegate@example.invalid",
        "commit", "-qm", "Delegate evaluation fixture")
    baseline = git(workspace, git_env, "rev-parse", "HEAD")

    # Retain user Git policy for the native worker and discard the parent repository's context.
    for key in git(workspace, git_env, "rev-parse", "--local-env-vars").splitlines():
        env.pop(key, None)
    run_status, run = delegate("run", env=env, request={
        "parent_sid": parent["parent_sid"], "parent_provider": parent["parent_provider"],
        "provider": "claude", "cwd": str(workspace), "owned_paths": ["probe.txt"],
        "task": "Read probe.txt with your local Read tool. Return its single line verbatim as your entire "
                "answer. Leave the workspace unchanged and do not call any external tools.",
        "model": model, "deadline_seconds": deadline_seconds, "workspace_owned": True, "read_only": True,
    })
    report["worker"] = {key: run[key] for key in ("outcome", "error", "job_id", "child_sid", "exit_code", "cleanup")
                        if key in run}
    report["worker"]["launcher_exit_code"] = run_status
    if run.get("outcome") != "completed" and run.get("summary"):
        report["worker"]["diagnostic"] = run["summary"]
    if not run.get("job_id"):
        return False

    answer_matches = run.get("summary", "").removesuffix("\n") == value
    workspace_error = None
    try:
        unchanged = (git(workspace, git_env, "rev-parse", "HEAD") == baseline
                     and not git(workspace, git_env, "status", "--porcelain", "--untracked-files=all",
                                 "--ignored=matching"))
    except (OSError, subprocess.SubprocessError) as exc:
        unchanged = None
        workspace_error = str(exc)
    denials = len(run["permission_denials"])
    accepted = (run["outcome"] == "completed" and run["exit_code"] == 0 and bool(run["child_sid"])
                and answer_matches and unchanged)
    evidence = (f"Native outcome={run['outcome']}. Exact probe answer={answer_matches}. "
                f"Git HEAD and worktree unchanged={unchanged}. Permission denials={denials}. "
                "An exact answer independently verifies the required read.")
    report["checks"] = {"exact_answer": answer_matches, "workspace_unchanged": unchanged, "permission_denials": denials}
    if workspace_error:
        report["checks"]["workspace_error"] = workspace_error
        evidence += f" Workspace verification failed. {workspace_error}"
    decision = "accepted" if accepted else "rejected"
    settlement_status, settlement = delegate("settle", env=env, request={
        "parent_sid": parent["parent_sid"], "job_id": run["job_id"], "decision": decision, "evidence": evidence,
    })
    report["settlement"] = {"requested": decision, "exit_code": settlement_status}
    if settlement_status != 0:
        report["settlement"]["error"] = settlement.get("error")
        return False

    status_code, status_info = delegate("status", "--parent", parent["parent_sid"], env=env)
    if status_code != 0:
        report["settlement"]["error"] = status_info.get("error")
        return False
    saved = next((job for job in status_info["delegations"] if job["job_id"] == run["job_id"]), {})
    report["settlement"]["verified"] = (
        saved.get("decision") == decision and saved.get("evidence") == evidence
        and saved.get("outcome") == run["outcome"] and saved.get("child_sid") == run["child_sid"]
        and saved.get("cleanup") == "complete" and job_released(status_info["active"], run["job_id"])
    )
    return accepted and run_status == 0 and report["settlement"]["verified"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path, help="new absolute directory for the Git fixture")
    parser.add_argument("--deadline", type=int, default=60, help="worker deadline in seconds (1–3600)")
    parser.add_argument("--model", help="explicit Claude model, or omit for the native default")
    args = parser.parse_args()
    if not args.workspace.is_absolute() or args.workspace.exists():
        parser.error("--workspace must be an absolute path that does not exist")
    if not 1 <= args.deadline <= 3600:
        parser.error("--deadline must be between 1 and 3600")
    report = {}
    try:
        passed = evaluate(args.workspace, args.deadline, args.model, report)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        report["error"] = str(exc)
        passed = False
    print(json.dumps({"passed": passed, **report}, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
