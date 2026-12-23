"""Deterministic subprocess and loss boundaries; no provider calls or user state."""
from __future__ import annotations

import io
import json
import os
import signal
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path

import pytest
from conftest import ACTOR, ORIGIN

from claudna import delegation as d
from claudna.session_store import readers
from claudna.session_store.fsio import atomic_write_json, ensure_dir, exclusive_lock
from claudna.session_store.project import load_lifecycle


@pytest.fixture
def job(store, tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDNA_SESSION_STORE", raising=False)
    parent = store.session("parent")
    parent.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=None, agent_cli="claude")
    work = tmp_path / "work"
    work.mkdir()
    (work / "code.txt").write_text("before")
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    subprocess.run(["git", "add", "code.txt"], cwd=work, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "commit", "-qm", "baseline"], cwd=work, check=True)
    req = d.Request(parent_sid="parent", parent_provider="claude", provider="codex", cwd=str(work),
                    owned_paths=["code.txt"], task="bounded task", model=None, deadline_seconds=10,
                    workspace_owned=True)
    return req, work


def worker(monkeypatch, code="", *, final=None, exit_code=0):
    records = [{"type": "thread.started", "thread_id": "native-child"},
               {"type": "item.completed", "item": {"type": "agent_message", "text": "observed"}},
               {"type": "turn.completed"}] if final is None else final
    script = code + "\nimport json,sys\n"
    script += "\n".join("print(" + repr(json.dumps(r)) + ",flush=True)" for r in records)
    script += f"\nsys.exit({exit_code})\n"
    monkeypatch.setattr(d, "native_command", lambda request: [sys.executable, "-c", script])


@pytest.fixture
def run_request(store, monkeypatch, capsys):
    def run(req):
        raw = json.dumps(req if isinstance(req, dict) else asdict(req)).encode()
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw)))
        code = d.main(["run", "--root", str(store.root), "--request", "-"])
        output = capsys.readouterr()
        assert output.err == ""
        return code, json.loads(output.out)

    return run


@pytest.fixture
def blocked_request(run_request, monkeypatch):
    monkeypatch.setattr(d, "native_command", lambda req: pytest.fail("blocked request must not launch"))

    def run(req):
        code, output = run_request(req)
        assert code == 1
        assert output.keys() == {"outcome", "error"}
        assert output["outcome"] == "blocked"
        return output["error"]

    return run


@pytest.mark.parametrize("operation", ["rev-parse", "status"])
def test_git_preflight_timeout_blocks(job, monkeypatch, blocked_request, operation):
    original_run = subprocess.run

    def git_timeout(command, **kwargs):
        if command[0] == "git" and operation in command[1:]:
            assert kwargs["timeout"] == 10
            raise subprocess.TimeoutExpired(command, 10)
        return original_run(command, **kwargs)

    monkeypatch.setattr(subprocess, "run", git_timeout)
    error = blocked_request(job[0])
    assert f"git {operation}" in error and "10 seconds" in error


def test_git_status_failure_reports_redacted_diagnostic(job, monkeypatch, blocked_request):
    original_run = subprocess.run

    def status_failure(command, **kwargs):
        if command[0] == "git" and "status" in command[1:]:
            return subprocess.CompletedProcess(command, 128, "", 'fatal: cannot read "index" token=fixture-secret\n'
                                               'hint: extra detail\n')
        return original_run(command, **kwargs)

    monkeypatch.setattr(subprocess, "run", status_failure)
    error = blocked_request(job[0])
    assert "git status" in error
    assert 'cannot read "index" token=[REDACTED]' in error
    assert "fixture-secret" not in error and "extra detail" not in error


def test_git_preflight_blocks_non_checkout(job, blocked_request, tmp_path, monkeypatch):
    plain_dir = tmp_path / "plain"
    plain_dir.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.resolve()))
    error = blocked_request(replace(job[0], cwd=str(plain_dir)))
    assert "existing Git checkout with a committed baseline" in error


def test_git_preflight_allows_clean_checkout(job, monkeypatch, run_request):
    worker(monkeypatch)
    code, output = run_request(job[0])
    assert code == 0
    assert (output["outcome"], output["cleanup"], output["child_sid"]) == ("completed", "complete", "native-child")


def test_run_records_child_cleans_bookkeeping_and_settles(store, job, monkeypatch):
    req, work = job
    worker(monkeypatch, "from pathlib import Path\nPath('code.txt').write_text('after')")
    result = d.run_job(req, store)
    assert (result.outcome, result.cleanup, result.child_sid) == ("completed", "complete", "native-child")
    assert (work / "code.txt").read_text() == "after"
    assert {p.name for p in (store.root / "delegation").iterdir()} == {".lock"}
    payload_path = store.session("parent").paths.delegation_record(result.job_id)
    assert json.loads(payload_path.read_text())["coordination_cleared"] is True
    payload = {"parent_sid": "parent", "job_id": result.job_id,
               "decision": "accepted", "evidence": "behavior check passed"}
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode())))
    assert d.main(["settle", "--root", str(store.root), "--request", "-"]) == 0
    d.settle(store, "parent", result.job_id, "accepted", "behavior check passed")
    shown = readers.show(store, "parent")
    assert shown["session"]["children"] == []
    assert shown["delegations"][0]["decision"] == "accepted"
    with pytest.raises(d.StoreError):
        d.settle(store, "parent", result.job_id, "rejected", "changed my mind")
    payload["evidence"] = 5
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode())))
    assert d.main(["settle", "--root", str(store.root), "--request", "-"]) == 1


def test_nonzero_exit_keeps_all_worker_edits(store, job, monkeypatch):
    req, work = job
    worker(monkeypatch, "from pathlib import Path\nPath('code.txt').write_text('partial')\n"
                       "Path('untracked.bin').write_bytes(b'\\x00partial')", exit_code=2)
    result = d.run_job(req, store)
    assert result.outcome == "failed" and result.cleanup == "complete"
    assert (work / "code.txt").read_text() == "partial"
    assert (work / "untracked.bin").read_bytes() == b"\x00partial"


@pytest.mark.parametrize("records", [
    [{"type": "turn.completed"}],
    [{"type": "thread.started", "thread_id": "native-child"}, {"type": "turn.failed"}],
    [{"type": "thread.started", "thread_id": "../escape"}, {"type": "turn.completed"}],
    [{"type": "thread.started", "thread_id": "native-child"}, {"type": "error", "message": "denied"},
     {"type": "turn.completed"}],
])
def test_incomplete_protocol_is_not_success(store, job, monkeypatch, records):
    worker(monkeypatch, final=records)
    result = d.run_job(job[0], store)
    assert result.outcome != "completed" and result.cleanup == "complete"


def test_oversized_record_is_drained_without_success(store, job, monkeypatch):
    worker(monkeypatch, "print('x' * (1024 * 1024 + 1),flush=True)")
    result = d.run_job(job[0], store)
    assert result.outcome == "protocol_error" and result.cleanup == "complete"
    assert len(result.summary.encode()) <= 65536


def test_startup_reconcile_defers_during_an_index_update(store):
    from concurrent.futures import ThreadPoolExecutor

    root = ensure_dir(store.root / "delegation")
    with ThreadPoolExecutor(max_workers=1) as pool:
        with d._coordination_lock(root / ".lock") as taken:
            assert taken
            assert pool.submit(d.reconcile, store).result(timeout=2) == {"outcome": "busy"}
    assert d.reconcile(store) == {"outcome": "idle"}


def test_busy_and_unknown_slots_never_launch(store, job, monkeypatch):
    req, _ = job
    monkeypatch.setattr(d, "native_command", lambda req: pytest.fail("must not launch"))
    root = store.root / "delegation"
    root.mkdir()
    with exclusive_lock(root / ".lock"):
        assert d.reconcile(store)["outcome"] == "busy"
        assert d.run_job(req, store).outcome == "busy"
    (root / "active.json").write_text(json.dumps({"job_id": "unknown", "phase": "running"}))
    assert d.reconcile(store)["outcome"] == "needs_attention"
    assert d.run_job(req, store).outcome == "needs_attention"
    assert (root / "active.json").exists()


@pytest.mark.parametrize("entry", ["reconcile", "disabled_run"])
def test_terminal_cleanup_retry_is_idempotent(store, job, monkeypatch, entry):
    from pathlib import Path

    worker(monkeypatch)
    original = Path.unlink
    def fail_active(path, *args, **kwargs):
        if path.name == "active.json":
            raise OSError("injected unlink failure")
        return original(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", fail_active)
        result = d.run_job(job[0], store)
    assert result.cleanup == "pending"
    assert readers.show(store, "parent")["delegations"][0]["cleanup"] == "pending"
    d.settle(store, "parent", result.job_id, "accepted", "behavior check passed")
    if entry == "disabled_run":
        with monkeypatch.context() as patch:
            patch.setenv("CLAUDNA_SESSION_STORE", "0")
            patch.setattr(d, "native_command", lambda req: pytest.fail("blocked request must not launch"))
            with pytest.raises(d.DelegationError, match="logging"):
                d.run_job(job[0], store)
    else:
        assert d.reconcile(store)["outcome"] == "cleaned"
    d.settle(store, "parent", result.job_id, "accepted", "behavior check passed")
    shown = readers.show(store, "parent")["delegations"][0]
    assert (shown["decision"], shown["evidence"], shown["cleanup"]) == (
        "accepted", "behavior check passed", "complete")
    assert d.reconcile(store)["outcome"] == "idle"
    timeline = readers.timeline(store, "parent")
    assert sum(e["data"].get("phase") == "finished" for e in timeline) == 1
    assert sum(e["data"].get("phase") == "cleaned" for e in timeline) == 1


@pytest.mark.parametrize("retired_parent", [False, True])
def test_terminal_history_failure_preserves_retry_without_rerun(store, job, monkeypatch, retired_parent):
    import shutil

    from claudna.session_store.store import SessionHandle

    worker(monkeypatch)
    original = SessionHandle._append_once
    def fail_finished(handle, kind, data, key, **kwargs):
        if data.get("phase") == "finished":
            raise OSError("injected history failure")
        return original(handle, kind, data, key, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(SessionHandle, "_append_once", fail_finished)
        result = d.run_job(job[0], store)
    assert result.cleanup == "pending"
    if retired_parent:
        session_dir = store.session("parent").paths.dir
        for child in session_dir.iterdir():
            if child.name == "delegation":
                continue
            shutil.rmtree(child) if child.is_dir() else child.unlink()
    monkeypatch.setattr(d, "native_command", lambda req: pytest.fail("must not relaunch"))
    recovery = d.reconcile(store)
    assert recovery["outcome"] == "cleaned"
    if retired_parent:
        assert recovery["warning"] and store.session("parent").exists()
        assert not store.session("parent").paths.lifecycle.exists()
        payload = store.session("parent").paths.delegation_record(result.job_id)
        assert payload.exists()
    assert not (store.root / "delegation/active.json").exists()


def test_deadline_is_failure_and_child_cannot_inherit_parent_logging(store, job, monkeypatch):
    worker(monkeypatch, "import os\nassert os.environ['CLAUDNA_SESSION_CHILD'] == '1'")
    ticks = iter([0, 20])
    monkeypatch.setattr(d.time, "monotonic", lambda: next(ticks, 20))
    result = d.run_job(job[0], store)
    assert result.outcome == "timeout" and result.cleanup == "complete"


def test_dirty_workspace_and_logging_opt_out_do_not_launch(store, job, monkeypatch):
    req, work = job
    monkeypatch.setattr(d, "native_command", lambda req: pytest.fail("must not launch"))
    (work / "code.txt").write_text("user edit")
    with pytest.raises(d.DelegationError, match="clean"):
        d.run_job(req, store)
    monkeypatch.setenv("CLAUDNA_SESSION_STORE", "0")
    with pytest.raises(d.DelegationError, match="logging"):
        d.run_job(req, store)


def prepare_one(store, req, **options):
    payload = dict(parent_sid=req.parent_sid, parent_provider=req.parent_provider, cwd=req.cwd,
                   workspace_owned=True, count=1, untracked_paths=[])
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(req.cwd)
        return d.prepare(store, **{**payload, **options})


def test_checkpoint_is_pinned_before_caller_resumes_and_retains_failed_edits(store, job, monkeypatch):
    req, work = job
    (work / ".gitignore").write_text("ignored\n")
    (work / "ignored").write_text("local")
    (work / "file [1]").write_bytes(b"\x00\x01")
    batch = prepare_one(store, req, untracked_paths=["file [1]"])
    receipt, = batch["worktrees"]
    child = Path(receipt["root"])
    assert not (child / "ignored").exists()
    assert (child / "file [1]").read_bytes() == b"\x00\x01"
    (work / "code.txt").write_text("parent continued")
    worker(monkeypatch, "from pathlib import Path\np = Path('code.txt')\np.write_text(p.read_text() + ' edit')",
           exit_code=1)
    result = d.run_job(replace(req, prepared=receipt), store)
    assert result.outcome == "failed" and result.cleanup == "complete"
    d.settle(store, req.parent_sid, result.job_id, "rejected", "partial edit")
    record = json.loads(store.session(req.parent_sid).paths.delegation_record(result.job_id).read_text())
    assert record["cwd"] == str(child) and record["base"] == batch["base"]
    assert (child / "code.txt").read_text() == "before edit"
    assert (work / "code.txt").read_text() == "parent continued"


@pytest.mark.parametrize("path", ["ignored", "code.txt", "../outside", "new*", ":(glob)*", "dir", ".git/index"])
def test_checkpoint_rejects_nonliteral_or_unavailable_inputs(store, job, path):
    req, work = job
    (work / ".gitignore").write_text("ignored\n")
    (work / "ignored").write_text("local")
    (work / "dir").mkdir()
    (work / "dir/file").touch()
    with pytest.raises(d.DelegationError, match="untracked"):
        prepare_one(store, req, untracked_paths=[path])
    assert not (work.parent / "work-worktrees").exists()


def test_checkpoint_does_not_trust_cached_index_stat(store, job):
    req, work = job
    code = work / "code.txt"
    index = work / ".git/index"
    d._git(req.cwd, "config", "core.trustctime", "false")
    code.write_text("staged")
    stamp = 1700000000
    os.utime(code, (stamp, stamp))
    d._git(req.cwd, "add", "code.txt")
    os.utime(index, (stamp, stamp))
    original = index.read_bytes()
    code.write_text("latest")
    os.utime(code, (stamp, stamp))
    assert d._git(req.cwd, "diff", "--name-only") == "code.txt"
    batch = prepare_one(store, req, count=2)
    for item in batch["worktrees"]:
        assert (Path(item["root"]) / "code.txt").read_text() == "latest"
    assert index.read_bytes() == original and index.stat().st_mtime == stamp


def test_checkpoint_keeps_split_index_readable(store, job):
    req, work = job

    def git(*args):
        return subprocess.check_output(["git", "--no-optional-locks", *args], cwd=work)

    git("config", "core.splitIndex", "true")
    git("config", "splitIndex.sharedIndexExpire", "now")
    git("config", "splitIndex.maxPercentChange", "0")
    git("update-index", "--split-index")
    index = work / ".git/index"
    original = index.read_bytes()
    shared = work / os.fsdecode(git("rev-parse", "--shared-index-path")).strip()
    (work / "code.txt").write_text("latest")
    receipt, = prepare_one(store, req)["worktrees"]
    assert (Path(receipt["root"]) / "code.txt").read_text() == "latest"
    assert index.read_bytes() == original and shared.is_file()
    assert git("show", ":code.txt") == b"before"


@pytest.mark.parametrize("race", ["directory", "repository", "crlf"])
def test_checkpoint_never_expands_untracked_selection(store, job, monkeypatch, race):
    req, work = job
    selected = work / "input\n"

    def replace_with_directory():
        selected.mkdir()
        (selected / "private").write_text("excluded")

    if race != "crlf":
        selected.touch()
        git = d._git

        def change_after_listing(*args, **kwargs):
            output = git(*args, **kwargs)
            if "--others" in args:
                selected.unlink()
                if race == "repository":
                    subprocess.run(["git", "clone", "-q", req.cwd, str(selected)], check=True)
                else:
                    replace_with_directory()
            return output

        monkeypatch.setattr(d, "_git", change_after_listing)
    else:
        (work / "input\r").touch()
        replace_with_directory()
    with pytest.raises(d.DelegationError, match="untracked"):
        prepare_one(store, req, untracked_paths=[selected.name])
    assert not (work.parent / "work-worktrees").exists()
    if race != "repository":
        oid = d._git(req.cwd, "hash-object", str(selected / "private"))
        assert subprocess.run(["git", "cat-file", "-e", oid], cwd=work).returncode != 0


@pytest.mark.parametrize("failure", [KeyboardInterrupt(), OSError("checkout failed"), "receipt"])
def test_prepare_reports_all_retained_paths(store, job, monkeypatch, capsys, failure):
    req, work = job
    git = d._git
    targets = []

    def interrupt(*args, **kwargs):
        if args[1:3] == ("worktree", "add"):
            targets.append(args[-2])
            if failure != "receipt" and sum(map(len, targets)) > 1000:
                raise failure
        return git(*args, **kwargs)

    dumps = json.dumps

    def interrupt_receipt(value, *args, **kwargs):
        if failure == "receipt" and isinstance(value, dict) and value.get("outcome") == "prepared":
            raise KeyboardInterrupt
        return dumps(value, *args, **kwargs)

    monkeypatch.setattr(json, "dumps", interrupt_receipt)
    monkeypatch.setattr(d, "_git", interrupt)
    monkeypatch.chdir(work)
    raw = dict(parent_sid=req.parent_sid, parent_provider=req.parent_provider, cwd=req.cwd,
               workspace_owned=True, count=2 if failure == "receipt" else 100, untracked_paths=[])
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(raw).encode())))
    assert d.main(["prepare", "--root", str(store.root), "--request", "-"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["outcome"] == "blocked" and result["retained_paths"] == targets
    assert all(Path(path).is_dir() for path in targets)


@pytest.mark.parametrize("hook", ["post-index-change", "post-checkout"])
def test_prepare_does_not_run_repository_write_hooks(store, job, monkeypatch, hook):
    req, work = job
    marker = work / "hook-output"
    monkeypatch.setenv("HOOK_MARKER", str(marker))
    script = work / ".git/hooks" / hook
    script.parent.mkdir(exist_ok=True)
    script.write_text('#!/bin/sh\nprintf invoked >> "$HOOK_MARKER"\n')
    script.chmod(0o755)
    (work / "code.txt").write_text("new contents")
    prepare_one(store, req)
    assert not marker.exists()
    assert b"core.hookspath" not in subprocess.check_output(["git", "config", "--local", "--list"], cwd=work)


@pytest.mark.parametrize("checkout_error", [False, True])
def test_prepare_publishes_only_one_receipt_on_late_cancellation(store, job, monkeypatch, capsys, checkout_error):
    req, work = job
    monkeypatch.chdir(work)
    raw = dict(parent_sid=req.parent_sid, parent_provider=req.parent_provider, cwd=req.cwd,
               workspace_owned=True, count=1, untracked_paths=[])
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(raw).encode())))
    original_print = print
    original_handler = signal.getsignal(signal.SIGINT)
    git = d._git

    def fail_checkout(*args, **kwargs):
        if checkout_error and args[1:3] == ("worktree", "add"):
            raise OSError("checkout failed")
        return git(*args, **kwargs)

    def interrupt_print(message, **kwargs):
        original_print(message, **kwargs)
        signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(d, "_git", fail_checkout)
    monkeypatch.setattr(d, "print", interrupt_print, raising=False)
    rc = d.main(["prepare", "--root", str(store.root), "--request", "-"])
    result = json.loads(capsys.readouterr().out)
    if checkout_error:
        assert rc == 1 and result["outcome"] == "blocked"
        retained, = result["retained_paths"]
        assert Path(retained).is_dir()
    else:
        assert rc == 0 and result["outcome"] == "prepared"
    assert signal.getsignal(signal.SIGINT) == original_handler


def test_checkpoint_clean_base_and_mismatched_receipts(store, job, blocked_request):
    req, work = job
    batch = prepare_one(store, req)
    receipt, = batch["worktrees"]
    assert batch["base"] == batch["head"] == d._git(req.cwd, "rev-parse", "HEAD")
    for field, value in (("base", "a" * 40), ("inode", 0), ("parent_sid", "other"), ("root", str(work))):
        assert "prepared" in blocked_request(replace(req, prepared={**receipt, field: value}))
    assert "prepared" in blocked_request(replace(req, prepared=receipt, read_only=True))
    (Path(receipt["root"]) / "code.txt").write_text("unreviewed")
    assert "clean" in blocked_request(replace(req, prepared=receipt))


def test_checkpoint_blocks_wrong_identity_or_redirected_git(store, job, monkeypatch):
    req, work = job
    with pytest.raises(d.DelegationError, match="owned-workspace"):
        prepare_one(store, req, workspace_owned=False)
    with pytest.raises(d.DelegationError, match="count"):
        prepare_one(store, req, count=True)
    with monkeypatch.context() as patch:
        patch.setenv("CODEX_THREAD_ID", "other")
        with pytest.raises(d.DelegationError, match="identity"):
            prepare_one(store, req)
    monkeypatch.setenv("GIT_INDEX_FILE", str(work / "other-index"))
    with pytest.raises(d.DelegationError, match="GIT_INDEX_FILE"):
        prepare_one(store, req)
    assert not (work / "other-index").exists()


@pytest.mark.parametrize("provider", ["codex", "claude"])
def test_native_fixture_and_same_provider_block(store, job, monkeypatch, provider):
    from dataclasses import replace
    from pathlib import Path

    fixture = json.loads((Path(__file__).parent / "fixtures/delegation" / (provider + ".json")).read_text())
    observed = d.NativeObservation(provider)
    for record in fixture["records"]:
        observed.read(json.dumps(record).encode())
    assert observed.sid and observed.completed and not observed.invalid
    monkeypatch.setattr(d, "native_command", lambda req: pytest.fail("unsupported direction must not launch"))
    with pytest.raises(d.DelegationError, match="same-provider"):
        d.run_job(replace(job[0], provider="claude"), store)


@pytest.mark.parametrize("subtype,is_error,exit_code,outcome", [
    ("success", False, 0, "completed"),
    ("error_max_turns", True, 0, "failed"),
    ("success", False, 2, "failed"),
])
def test_claude_denials_are_reported_separately_from_native_completion(
        store, job, monkeypatch, subtype, is_error, exit_code, outcome):
    from dataclasses import replace

    parent = store.session("codex-parent")
    parent.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=None, agent_cli="codex")
    monkeypatch.setenv("CODEX_SESSION_ID", parent.sid)
    denial = {"tool_name": "Bash", "tool_use_id": "denied-diagnostic",
              "tool_input": {"command": 'echo "exit=$?"'}}
    worker(monkeypatch, final=[{"type": "result", "subtype": subtype, "is_error": is_error,
                               "session_id": "native-claude-child", "result": "observed",
                               "permission_denials": [denial]}], exit_code=exit_code)
    result = d.run_job(replace(job[0], parent_sid="codex-parent", parent_provider="codex", provider="claude"), store)
    assert result.outcome == outcome and result.cleanup == "complete"
    assert result.permission_denials == [denial]
    shown = readers.show(store, "codex-parent")["delegations"][0]
    assert shown["permission_denials"] == 1 and not shown.get("decision")


def test_claude_command_leaves_permission_policy_to_native_settings(job, monkeypatch):
    from dataclasses import replace

    monkeypatch.setattr(d.shutil, "which", lambda name: "/native/" + name)
    req = replace(job[0], parent_provider="codex", provider="claude")
    assert d.native_command(req) == ["/native/claude", "--print", "--output-format", "json",
                                     "--permission-prompts", "none"]


@pytest.mark.parametrize("after_append", [False, True])
def test_settlement_permission_error_requires_readback_before_retry(
        store, job, monkeypatch, capsys, after_append):
    from claudna.session_store import store as storage

    worker(monkeypatch)
    result = d.run_job(job[0], store)
    parent = store.session("parent")
    request = {"parent_sid": "parent", "job_id": result.job_id,
               "decision": "accepted", "evidence": "Compared the worker answer to the source"}

    def deny(*args, **kwargs):
        raise PermissionError("blocked by the coordinator sandbox")

    with monkeypatch.context() as blocked:
        blocked.setattr(storage, "refresh" if after_append else "exclusive_lock", deny)
        blocked.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(request).encode())))
        assert d.main(["settle", "--root", str(store.root), "--request", "-"]) == 1
    output = json.loads(capsys.readouterr().out)
    assert output["reason"] == "settlement_permission_denied"
    assert "status --parent" in output["action"]
    assert "evidence" not in output
    record, = readers.show(store, "parent")["delegations"]
    assert record["cleanup"] == "complete" and record["job_id"] == result.job_id
    if after_append:
        assert record["decision"] == "accepted" and record["evidence"] == request["evidence"]
    else:
        assert "decision" not in record
        d.settle(store, **request)
    transitions = [e["data"]["phase"] for e in load_lifecycle(parent.paths).events
                   if e["kind"] == "delegation.updated"]
    assert transitions.count("accepted") == transitions.count("started") == 1


def test_opposite_settlements_are_atomic(store, job, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Lock

    from claudna.session_store.store import StoreError

    worker(monkeypatch)
    result = d.run_job(job[0], store)
    barrier, append_lock = Barrier(2), Lock()
    original_load, original_record = d.load_lifecycle, d.record_delegation

    def synchronized_read(paths):
        history = original_load(paths)
        barrier.wait(timeout=10)  # Both callers observed the same undecided history.
        return history

    def serialized_append(*args, **kwargs):
        with append_lock:
            return original_record(*args, **kwargs)

    monkeypatch.setattr(d, "load_lifecycle", synchronized_read)
    monkeypatch.setattr(d, "record_delegation", serialized_append)

    def decide(decision):
        try:
            d.settle(store, "parent", result.job_id, decision, "checked")
            return True
        except StoreError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(decide, ["accepted", "rejected"]))
    assert sorted(outcomes) == [False, True]
    decisions = [e for e in readers.timeline(store, "parent")
                 if e["data"].get("phase") in ("accepted", "rejected")]
    assert len(decisions) == 1


@pytest.mark.parametrize("error,outcome", [(KeyboardInterrupt, "cancelled"), (OSError, "failed")])
def test_handled_observation_failure_reaps_and_cleans(store, job, monkeypatch, error, outcome):
    worker(monkeypatch, "import time\ntime.sleep(60)")
    original = d.subprocess.Popen
    processes = []

    def launch(*args, **kwargs):
        process = original(*args, **kwargs)
        processes.append(process)
        return process

    def interrupt(selector, timeout):
        raise error("controlled interruption")

    monkeypatch.setattr(d.subprocess, "Popen", launch)
    monkeypatch.setattr(d.selectors.DefaultSelector, "select", interrupt)
    result = d.run_job(job[0], store)
    assert result.outcome == outcome and result.cleanup == "complete"
    assert processes and all(p.poll() is not None for p in processes)
    assert d.reconcile(store)["outcome"] == "idle"


@pytest.mark.parametrize("stuck", [False, True])
def test_unverified_group_cancellation_retains_the_slot(store, job, monkeypatch, stuck):
    worker(monkeypatch, "import time; time.sleep(5)" if stuck else "pass")
    children = []
    popen = d.subprocess.Popen

    def track(command, *args, **kwargs):
        process = popen(command, *args, **kwargs)
        if kwargs.get("start_new_session"):
            children.append(process)
        return process

    def interrupt(*_):
        raise KeyboardInterrupt

    def deny(*_):
        raise PermissionError

    monkeypatch.setattr(d.selectors.DefaultSelector, "select", interrupt)
    monkeypatch.setattr(d.os, "killpg", deny)
    monkeypatch.setattr(d.subprocess, "Popen", track)
    try:
        result = d.run_job(job[0], store)
        if stuck:
            assert children[0].poll() is None  # Returned while cancellation was still unverified.
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=5)
    assert result.outcome == "incomplete" and result.cleanup == "needs_attention"
    assert result.coordination["job_id"] == result.job_id and result.coordination["category"] == "unresolved_worker"
    assert d.run_job(job[0], store).outcome == "needs_attention"
    assert (store.root / "delegation/active.json").exists()
    assert readers.show(store, "parent")["delegations"][0]["phase"] == "started"


@pytest.mark.parametrize("sig", ["SIGTERM", "SIGHUP"])
def test_cli_signals_use_the_owned_worker_cancellation_path(store, job, sig):
    import dataclasses
    from pathlib import Path

    script = f"""
import os, signal, sys
sys.path.insert(0, {str(Path(d.__file__).resolve().parents[1])!r})
from claudna import delegation as d
d.native_command = lambda request: [sys.executable, '-c', 'import time; time.sleep(20)']
d.selectors.DefaultSelector.select = lambda selector, timeout: os.kill(os.getpid(), signal.{sig})
raise SystemExit(d.main())
"""
    result = subprocess.run([sys.executable, "-c", script, "run", "--root", str(store.root), "--request", "-"],
                            input=json.dumps(dataclasses.asdict(job[0])), text=True,
                            capture_output=True, timeout=30)
    output = json.loads(result.stdout)
    assert result.returncode == 1 and output["outcome"] == "cancelled" and output["cleanup"] == "complete"
    assert not (store.root / "delegation/active.json").exists()


@pytest.mark.parametrize("stage", ["argv", "prompt"])
def test_prelaunch_encoding_failure_does_not_protect_a_nonexistent_worker(store, job, monkeypatch, stage):
    from dataclasses import replace

    command = [sys.executable, "-c", "pass"] + (["\0"] if stage == "argv" else [])
    monkeypatch.setattr(d, "native_command", lambda request: command)
    req = replace(job[0], owned_paths=["\ud800"]) if stage == "prompt" else job[0]
    result = d.run_job(req, store)
    assert result.outcome == "failed" and result.cleanup == "complete" and result.exit_code is None
    assert d.reconcile(store)["outcome"] == "idle"


def _write_active_payload(store, state, pointer=None):
    payload = store.session(state["parent_sid"]).paths.delegation_record(state["job_id"])
    ensure_dir(payload.parent)
    atomic_write_json(payload, state, durable=True)
    active = ensure_dir(store.root / "delegation") / "active.json"
    atomic_write_json(active, d._pointer(state) if pointer is None else pointer, durable=True)
    return active, payload


def test_grok_lost_reply_keeps_both_routes_blocked_until_original_exit(store, job, monkeypatch, tmp_path):
    sid = "00000000-0000-4000-8000-000000000002"
    files = tmp_path / sid / "files"
    files.mkdir(parents=True)
    for key in ("CODEX_THREAD_ID", "CODEX_SESSION_ID", "CLAUDE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "GROK_SESSION_ID"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("CURSOR_AGENT", "1")
    monkeypatch.setenv("CURSOR_CONVERSATION_ID", sid)
    monkeypatch.setenv("CURSOR_AGENT_STORE_FILES_DIR", str(files))
    monkeypatch.setattr(d, "_worker_problem", lambda provider: None)
    monkeypatch.setattr(d, "native_command", lambda request: ["fixture"])
    req = replace(job[0], parent_sid=sid, parent_provider="grok-build")

    def lost(*args):
        raise OSError("lost connection")

    monkeypatch.setattr(d, "_observe", lost)
    first = d.run_job(req, store)
    assert first.cleanup == "needs_attention"
    assert store.session(sid).paths.delegation_record(first.job_id).exists()
    monkeypatch.setattr(d, "_observe", lambda *_: pytest.fail("no second launch"))
    check = d.preflight(store, "grok-build", "claude")
    assert check["outcome"] == "ready" and check["coordination"]["job_id"] == first.job_id
    assert check["coordination"]["category"] == "unresolved_worker"
    monkeypatch.setattr(d, "_worker_problem", lambda *_: pytest.fail("do not poll another worker on conflict"))
    denied = d.run_job(replace(req, provider="claude"), store)
    assert not denied.job_id and denied.coordination["job_id"] == first.job_id
    assert len(readers.show(store, sid)["delegations"]) == 1


def test_payload_written_before_pointer_and_orphan_blocks_relaunch(store, job, monkeypatch):
    req, _ = job
    monkeypatch.setattr(d, "native_command", lambda request: [sys.executable, "-c", "pass"])
    monkeypatch.setattr(d, "_observe", lambda *args: pytest.fail("pointer crash must happen before launch"))
    monkeypatch.setattr(d, "_save_pointer", lambda *args: (_ for _ in ()).throw(OSError("pointer crash")))
    with pytest.raises(OSError, match="pointer crash"):
        d.run_job(req, store)
    payloads = list(store.session("parent").paths.delegation.glob("*.json"))
    assert len(payloads) == 1
    assert not (store.root / "delegation" / "active.json").exists()
    assert d.reconcile(store)["outcome"] == "needs_attention"
    assert d.run_job(req, store).outcome == "needs_attention"


def test_uncleaned_terminal_payload_recovers_cleaned_event_without_relaunch(store, job, monkeypatch):
    worker(monkeypatch)
    record = d.record_delegation

    def fail_cleaned(parent, job_id, phase, data):
        if phase == "cleaned":
            raise OSError("simulated crash after pointer removal")
        return record(parent, job_id, phase, data)

    monkeypatch.setattr(d, "record_delegation", fail_cleaned)
    result = d.run_job(job[0], store)
    assert result.cleanup == "pending"
    active = store.root / "delegation" / "active.json"
    payload = store.session("parent").paths.delegation_record(result.job_id)
    assert not active.exists() and payload.exists()

    monkeypatch.setattr(d, "record_delegation", record)
    assert d.reconcile(store) == {"outcome": "recovered", "job_ids": [result.job_id]}
    events = [event for event in load_lifecycle(store.session("parent").paths).events
              if event["kind"] == "delegation.updated" and event["data"]["job_id"] == result.job_id]
    assert [event["data"]["phase"] for event in events].count("finished") == 1
    assert [event["data"]["phase"] for event in events].count("cleaned") == 1
    assert payload.exists() and json.loads(payload.read_text())["coordination_cleared"] is True
    assert d.reconcile(store)["outcome"] == "idle"


def test_cleared_but_nonterminal_orphan_payload_still_blocks_relaunch(store, job, monkeypatch):
    state = {"version": 1, "job_id": "job-cleared-running", "parent_sid": "parent",
             "parent_provider": "claude", "provider": "codex", "cwd": "/work", "base": "0" * 40,
             "phase": "running", "outcome": "incomplete", "child_sid": None, "exit_code": None,
             "coordination_cleared": True}
    payload = store.session("parent").paths.delegation_record(state["job_id"])
    ensure_dir(payload.parent)
    atomic_write_json(payload, state, durable=True)
    before = payload.read_bytes()
    monkeypatch.setattr(d, "native_command", lambda request: pytest.fail("must not launch"))

    assert d.reconcile(store)["outcome"] == "needs_attention"
    assert d.run_job(job[0], store).outcome == "needs_attention"
    assert payload.read_bytes() == before


def test_no_coordination_or_payload_is_read_only_idle(store):
    root = store.root / "delegation"
    assert not root.exists()

    assert d.reconcile(store)["outcome"] == "idle"
    assert not root.exists()


def test_active_coordination_file_is_a_minimal_pointer_to_durable_payload(store, job, monkeypatch):
    worker(monkeypatch)
    observe = d._observe
    seen = {}

    def inspect_before_launch(command, request):
        index = json.loads((store.root / "delegation" / "active.json").read_text())
        assert set(index) == {"version", "jobs"} and index["version"] == 2
        active, = index["jobs"]
        payload = store.session(request.parent_sid).paths.delegation_record(active["job_id"])
        state = json.loads(payload.read_text())
        seen.update(active=active, state=state)
        return observe(command, request)

    monkeypatch.setattr(d, "_observe", inspect_before_launch)
    result = d.run_job(job[0], store)
    assert result.cleanup == "complete"
    assert set(seen["active"]) == {"version", "job_id", "parent_sid", "parent_provider"}
    assert seen["active"] == d._pointer(seen["state"])
    assert seen["state"]["phase"] == "running"


def test_missing_payload_and_pointer_payload_mismatch_are_preserved(store, job):
    req, _ = job
    root = ensure_dir(store.root / "delegation")
    pointer = {"version": 1, "job_id": "job-a", "parent_sid": req.parent_sid,
               "parent_provider": req.parent_provider}
    atomic_write_json(root / "active.json", pointer)
    assert d.reconcile(store)["outcome"] == "needs_attention"
    assert (root / "active.json").exists()

    malformed_payload = store.session(req.parent_sid).paths.delegation_record("job-a")
    ensure_dir(malformed_payload.parent)
    malformed_payload.write_text('{"version": 1}')
    before = malformed_payload.read_bytes()
    assert d.reconcile(store)["outcome"] == "needs_attention"
    assert malformed_payload.read_bytes() == before

    state = {**pointer, "version": 1, "provider": "codex", "cwd": str(job[1]), "base": "0" * 40,
             "phase": "finished", "outcome": "completed", "child_sid": "child", "exit_code": 0,
             "coordination_cleared": False}
    active, payload = _write_active_payload(store, state)
    mismatched = {**pointer, "parent_provider": "codex"}
    atomic_write_json(active, mismatched)
    assert d.reconcile(store)["outcome"] == "needs_attention"
    assert active.exists() and payload.exists()


@pytest.mark.parametrize("field,value", [
    ("parent_provider", []), ("parent_provider", {}), ("parent_provider", None),
    ("provider", []), ("provider", {}), ("provider", None),
    ("phase", []), ("phase", {}), ("phase", None),
    ("outcome", []), ("outcome", {}), ("outcome", None),
])
def test_malformed_payload_values_are_retained_byte_for_byte(store, field, value):
    state = {"version": 1, "job_id": "job-malformed", "parent_sid": "parent",
             "parent_provider": "claude", "provider": "codex", "cwd": "/work", "base": "0" * 40,
             "phase": "finished", "outcome": "completed", "child_sid": None, "exit_code": 0,
             "coordination_cleared": False}
    active, payload = _write_active_payload(store, state)
    malformed = {**state, field: value}
    atomic_write_json(payload, malformed, durable=True)
    before = payload.read_bytes()

    assert d.reconcile(store)["outcome"] == "needs_attention"
    assert active.exists() and payload.read_bytes() == before


@pytest.mark.parametrize("value", [[], {}, None])
def test_malformed_pointer_provider_is_retained_byte_for_byte(store, value):
    state = {"version": 1, "job_id": "job-pointer-malformed", "parent_sid": "parent",
             "parent_provider": "claude", "provider": "codex", "cwd": "/work", "base": "0" * 40,
             "phase": "finished", "outcome": "completed", "child_sid": None, "exit_code": 0,
             "coordination_cleared": False}
    active, payload = _write_active_payload(store, state)
    pointer = {**d._pointer(state), "parent_provider": value}
    atomic_write_json(active, pointer, durable=True)
    before = active.read_bytes()

    assert d.reconcile(store)["outcome"] == "needs_attention"
    assert active.read_bytes() == before and payload.exists()


def test_terminal_payload_with_missing_parent_clears_only_pointer(store):
    state = {"version": 1, "job_id": "job-terminal", "parent_sid": "retired-parent",
             "parent_provider": "claude", "provider": "codex", "cwd": "/work", "base": "0" * 40,
             "phase": "finished", "outcome": "completed", "child_sid": None, "exit_code": 0,
             "coordination_cleared": False}
    active, payload = _write_active_payload(store, state)
    report = d.reconcile(store)
    assert report["outcome"] == "cleaned" and report["warning"]
    assert not active.exists() and payload.exists()
    assert json.loads(payload.read_text())["coordination_cleared"] is True

    # A later SessionStart for that same ID cannot recreate the retired history.
    parent = store.session("retired-parent")
    parent.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=None, agent_cli="claude")
    before = parent.paths.lifecycle.read_bytes(), payload.read_bytes()
    for dry_run in (True, False, False):
        report = d.reconcile(store, dry_run=dry_run)
        assert report["outcome"] == "idle"
        issue, = report["diagnostics"]
        assert (issue["category"], issue["parent_sid"], issue["job_id"]) == (
            "missing_finished", parent.sid, state["job_id"])
    assert before == (parent.paths.lifecycle.read_bytes(), payload.read_bytes())
    with pytest.raises(d.DelegationError, match="no observed finish"):
        d.settle(store, parent.sid, state["job_id"], "accepted", "cannot infer this")


def _codex_parent(store, monkeypatch):
    parent = store.session("other")
    parent.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=None, agent_cli="codex")
    monkeypatch.setattr(d.shutil, "which", lambda name: "/native/" + name)
    return parent


def test_codex_session_end_during_git_checks_blocks_admission(store, job, monkeypatch):
    parent = _codex_parent(store, monkeypatch)
    monkeypatch.setenv("CODEX_THREAD_ID", parent.sid)
    request = replace(job[0], parent_sid=parent.sid, parent_provider="codex", provider="claude")
    baseline = d._baseline

    def close_during_baseline(req):
        base = baseline(req)
        parent.close_session("other")
        return base

    monkeypatch.setattr(d, "_baseline", close_during_baseline)
    monkeypatch.setattr(d, "_observe", lambda *_: pytest.fail("worker must not launch after SessionEnd"))
    with pytest.raises(d.StoreError, match="closed"):
        d.run_job(request, store)
    assert not readers.show(store, parent.sid)["delegations"]
    assert not list(parent.paths.dir.glob("delegation/*.json"))
    assert not (store.root / "delegation" / "active.json").exists()
    assert d.reconcile(store) == {"outcome": "idle"}


def test_closed_codex_parent_can_finish_but_cannot_launch_until_resume(store, job, monkeypatch):
    parent = _codex_parent(store, monkeypatch)
    monkeypatch.setenv("CODEX_THREAD_ID", parent.sid)
    request = replace(job[0], parent_sid=parent.sid, parent_provider="codex", provider="claude")
    worker(monkeypatch, final=[{"type": "result", "subtype": "success", "is_error": False,
                               "session_id": "native-claude-child", "result": "observed", "permission_denials": []}])
    observe = d._observe

    def close_during_job(*args):
        parent.close_session("other")
        return observe(*args)

    with monkeypatch.context() as patch:
        patch.setattr(d, "_observe", close_during_job)
        finished = d.run_job(request, store)
        assert (finished.outcome, finished.cleanup) == ("completed", "complete")
    check = d.codex_preflight(store)
    with pytest.raises(d.ParentUnavailable, match="closed"):
        d.run_job(request, store)
    assert check["outcome"] == "blocked" and check["reason"] == "parent_closed"
    assert len(readers.show(store, parent.sid)["delegations"]) == 1
    parent.open_session("resume", actor=ACTOR, origin=ORIGIN, transcript_path=None, agent_cli="codex")
    assert d.codex_preflight(store)["outcome"] == "ready"
    assert d.run_job(request, store).outcome == "completed"


def _other_preflight(store):
    # Simulate another host without changing the Claude launcher's identity.
    with pytest.MonkeyPatch.context() as shell:
        shell.setenv("CODEX_THREAD_ID", "other")
        return d.codex_preflight(store)


def test_preflight_does_not_reserve_capacity_and_cleanup_cannot_race_a_launch(store, job, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    _codex_parent(store, monkeypatch)
    entered, release = Event(), Event()
    worker(monkeypatch)
    observe = d._observe

    def paused(*args):
        entered.set()
        assert release.wait(10)
        return observe(*args)

    monkeypatch.setattr(d, "_observe", paused)
    with ThreadPoolExecutor(max_workers=1) as pool:
        launch = pool.submit(d.run_job, job[0], store)
        try:
            assert entered.wait(10)
            assert _other_preflight(store)["outcome"] == "ready"
            assert d.run_job(job[0], store).outcome == "busy"
            assert d.reconcile(store)["outcome"] == d.reconcile(store, dry_run=True)["outcome"] == "busy"
        finally:
            release.set()
        assert launch.result().cleanup == "complete"
    assert _other_preflight(store)["outcome"] == "ready"
    assert len(readers.show(store, "parent")["delegations"]) == 1


@pytest.mark.parametrize("mode", ["readers", "editors", "worktrees"])
def test_simultaneous_admission_and_exit(store, job, monkeypatch, mode):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    req, work = job
    first = replace(req, read_only=mode == "readers")
    second = replace(first, owned_paths=["other.txt"])
    if mode == "worktrees":
        second = replace(second, cwd=str(work.parent / "other"))
        subprocess.run(["git", "worktree", "add", "-q", "--detach", second.cwd], cwd=work, check=True)
    start, running = Barrier(2), Barrier(2)
    worker(monkeypatch)
    observe = d._observe

    def overlapping(command, request):
        running.wait(timeout=10)  # Each successful worker stays live until the other request is accounted for.
        return observe(command, request)

    def launch(request):
        start.wait(timeout=10)
        result = d.run_job(request, store)
        if result.outcome == "busy":
            running.wait(timeout=10)
        return result

    monkeypatch.setattr(d, "_observe", overlapping)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(launch, [first, second]))
    finished = [result for result in results if result.cleanup == "complete"]
    if mode == "editors":
        refused, = (result for result in results if result.outcome == "busy")
        assert not refused.job_id and refused.coordination["job_id"] == finished[0].job_id
    assert len(finished) == (1 if mode == "editors" else 2)
    assert all(result.outcome == "completed" for result in finished)
    assert {job["job_id"] for job in readers.show(store, "parent")["delegations"]} == {
        result.job_id for result in finished}
    assert d.reconcile(store) == {"outcome": "idle"}


def test_lost_owner_protects_only_its_worktree_and_survives_peer_recovery(store, job, monkeypatch):
    req, work = job
    peer = req
    work = work.with_name("work-worktrees")
    subprocess.run(["git", "clone", "-q", peer.cwd, str(work)], check=True)
    req = replace(req, cwd=str(work))
    worker(monkeypatch)
    with monkeypatch.context() as patch:
        def lost(*args):
            raise OSError("uncertain worker exit")
        patch.setattr(d, "_observe", lost)
        lost_job = d.run_job(replace(req, read_only=True), store)
    assert lost_job.cleanup == "needs_attention"
    with pytest.raises(d.DelegationError, match="unresolved worker"):
        prepare_one(store, req)
    with pytest.raises(d.DelegationError, match="destination"):
        prepare_one(store, peer)
    assert not list(work.glob("delegate-*"))
    index = store.root / "delegation/active.json"
    before = json.loads(index.read_text())
    payload = store.session(req.parent_sid).paths.delegation_record(lost_job.job_id)
    original = payload.read_bytes()
    for read_only in (True, False):
        conflict = d.run_job(replace(req, read_only=read_only), store)
        assert conflict.outcome == "needs_attention" and conflict.coordination["job_id"] == lost_job.job_id
    with monkeypatch.context() as patch:
        def interrupted(*args):
            raise OSError("interrupted removal")
        patch.setattr(d, "_clear_pointer", interrupted)
        pending = d.run_job(peer, store)
    assert pending.cleanup == "pending" and len(json.loads(index.read_text())["jobs"]) == 2
    assert d.reconcile(store, dry_run=True)["diagnostics"][0]["job_id"] == pending.job_id
    assert d.reconcile(store)["job_id"] == lost_job.job_id
    assert json.loads(index.read_text()) == before and payload.read_bytes() == original
    assert d.run_job(peer, store).cleanup == "complete"
    assert d.run_job(req, store).coordination["job_id"] == lost_job.job_id


@pytest.mark.parametrize("stage", [
    "running", "started", "pointer", "observed", "terminal", "link", "finished", "cleared", "unlink", "cleaned",
])
def test_interrupted_persistence_never_duplicates_work(stage, store, job, monkeypatch):
    """Crash immediately after each durable step, including exit before its durable save."""
    class Crash(BaseException):
        pass

    calls = []
    worker(monkeypatch)
    parent = store.session("parent")
    _codex_parent(store, monkeypatch)
    with monkeypatch.context() as patch:
        def interrupt(owner, name, boundary):
            original = getattr(owner, name)

            def wrapper(*args, **kwargs):
                value = original(*args, **kwargs)
                if name == "_observe":
                    calls.append("launch")
                if boundary(*args, **kwargs) == stage:
                    raise Crash
                return value

            patch.setattr(owner, name, wrapper)

        interrupt(d, "_save_payload", lambda _, s: "cleared" if s["coordination_cleared"] else
                  "terminal" if s["phase"] == "finished" else "running")
        interrupt(d, "record_delegation", lambda _, job, phase, data: phase)
        interrupt(d, "_save_pointer", lambda *_: "pointer")
        interrupt(d, "_observe", lambda *_: "observed")
        interrupt(d.SessionHandle, "link_child", lambda *_, **kw: "link")
        interrupt(d, "_clear_pointer", lambda *_: "unlink")
        with pytest.raises(Crash):
            d.run_job(job[0], store)
    assert len(calls) == int(stage not in ("running", "started", "pointer"))
    monkeypatch.setattr(d, "_observe", lambda *_: pytest.fail("no replay of an interrupted job"))
    files = [p for p in store.root.rglob("*") if p.is_file()]
    before = {p: p.read_bytes() for p in files}
    check = _other_preflight(store)
    audit = d.reconcile(store, dry_run=True)
    assert before == {p: p.read_bytes() for p in store.root.rglob("*") if p.is_file()}
    if stage in ("running", "started", "pointer", "observed"):
        if stage in ("running", "started"):
            assert check["outcome"] == "blocked" and check["reason"] == "unresolved_worker"
        else:
            assert check["outcome"] == "ready" and check["coordination"]["scope"] == "workspace"
            assert check["coordination"]["category"] == "unresolved_worker"
        result = d.run_job(job[0], store)
        assert not result.job_id and result.coordination == audit == d.reconcile(store)
        assert audit["parent_sid"] == parent.sid and audit["job_id"] and audit["action"]
        assert before == {p: p.read_bytes() for p in files}
        return
    assert check["outcome"] == "ready"
    if stage != "cleaned":
        issue, = audit["diagnostics"]
        assert issue["category"] == ("missing_cleaned" if stage == "unlink" else "terminal_pointer")
    d.reconcile(store)
    assert d.reconcile(store) == {"outcome": "idle"}
    events = [e["data"] for e in load_lifecycle(parent.paths).events if "job_id" in e["data"]]
    assert [data.get("phase", "link") for data in events] == ["started", "link", "finished", "cleaned"]


def test_missing_cleanup_is_replayed_and_launch_continues_in_same_call(store, job, monkeypatch):
    worker(monkeypatch)
    record = d.record_delegation

    def fail_cleaned(parent, job_id, phase, data):
        if phase == "cleaned":
            raise OSError
        return record(parent, job_id, phase, data)

    with monkeypatch.context() as patch:
        patch.setattr(d, "record_delegation", fail_cleaned)
        first = d.run_job(job[0], store)
    assert first.cleanup == "pending"
    second = d.run_job(job[0], store)
    assert second.job_id != first.job_id and second.outcome == "completed"
    assert [j["cleanup"] for j in readers.show(store, "parent")["delegations"]] == ["complete", "complete"]
    assert d.reconcile(store) == {"outcome": "idle"}


def test_read_only_historical_cleanup_does_not_block_another_parent(store, job, monkeypatch):
    record = d.record_delegation

    def read_only(parent, job_id, phase, data):
        if parent.sid == "parent" and phase == "cleaned":
            raise PermissionError("archived history")
        return record(parent, job_id, phase, data)

    with monkeypatch.context() as patch:
        patch.setattr(d, "record_delegation", read_only)
        worker(patch)
        old = d.run_job(job[0], store)
        assert old.cleanup == "pending"
        parent = _codex_parent(store, patch)
        patch.setenv("CODEX_THREAD_ID", parent.sid)
        req = replace(job[0], parent_sid=parent.sid, parent_provider="codex", provider="claude")
        worker(patch, final=[{"type": "result", "subtype": "success", "is_error": False,
                              "session_id": "child", "permission_denials": []}])
        for _ in range(2):
            assert d.codex_preflight(store)["outcome"] == "ready"
            result = d.run_job(req, store)
            assert result.job_id and result.outcome == "completed" and result.cleanup == "complete"
            issue, = d.reconcile(store)["diagnostics"]
            assert (issue["category"], issue["parent_sid"], issue["job_id"]) == ("cleanup_write", "parent", old.job_id)
    assert len(readers.show(store, parent.sid)["delegations"]) == 2
    assert d.reconcile(store) == {"outcome": "recovered", "job_ids": [old.job_id]}
    assert d.reconcile(store) == {"outcome": "idle"}


@pytest.mark.parametrize("phase", ["link", "finished", "cleaned", "accepted"])
def test_settlement_refuses_inconsistent_child_history(store, job, monkeypatch, phase):
    worker(monkeypatch)
    result = d.run_job(job[0], store)
    parent = store.session("parent")
    if phase == "accepted":
        d.settle(store, parent.sid, result.job_id, "accepted", "checked")
    events = load_lifecycle(parent.paths).events
    changed = next(e["data"] for e in events if e["data"].get("job_id") == result.job_id
                   and e["data"].get("phase", "link") == phase)
    changed["child_sid"] = "different"
    parent.paths.lifecycle.write_text("".join(json.dumps(e) + "\n" for e in events))
    record, = readers.show(store, parent.sid)["delegations"]
    assert record.get("history_conflict") and "decision" not in record
    with pytest.raises(d.StoreError, match="conflicting delegation history"):
        d.settle(store, parent.sid, result.job_id, "accepted", "checked")
    assert load_lifecycle(parent.paths).events == events


@pytest.mark.parametrize("damage", ["duplicate", "replaced"])
def test_settlement_rechecks_one_matching_finish_under_lock(store, job, monkeypatch, damage):
    worker(monkeypatch)
    result = d.run_job(job[0], store)
    parent = store.session("parent")
    record = d.record_delegation

    def restore_before_append(handle, job_id, phase, data):
        events = load_lifecycle(handle.paths).events
        finish = next(e for e in events if e["data"].get("phase") == "finished")
        if damage == "duplicate":
            events.append(finish)
        else:
            finish["data"]["child_sid"] = "different"
        handle.paths.lifecycle.write_text("".join(json.dumps(e) + "\n" for e in events))
        return record(handle, job_id, phase, data)

    monkeypatch.setattr(d, "record_delegation", restore_before_append)
    with pytest.raises(d.StoreError, match="matching observed finish"):
        d.settle(store, parent.sid, result.job_id, "accepted", "checked")
    assert not any(e["data"].get("phase") == "accepted" for e in load_lifecycle(parent.paths).events)


def test_historical_cleanup_write_error_cannot_hide_changed_evidence(store, job, monkeypatch):
    worker(monkeypatch)
    record = d.record_delegation

    def interrupted_append(parent, job_id, phase, data):
        if phase == "cleaned":
            raise PermissionError
        return record(parent, job_id, phase, data)

    monkeypatch.setattr(d, "record_delegation", interrupted_append)
    first = d.run_job(job[0], store)
    assert first.cleanup == "pending"

    def conflicting_append(parent, job_id, phase, data):
        assert phase == "cleaned" and job_id == first.job_id
        parent.append("delegation.updated", {**data, "job_id": job_id, "phase": phase, "child_sid": "different"})
        raise OSError("failed after conflicting restore")

    monkeypatch.setattr(d, "record_delegation", conflicting_append)
    result = d.run_job(job[0], store)
    assert not result.job_id and result.coordination["category"] == "history_conflict"


def test_cleanup_rechecks_the_observed_finish_at_append(store, job, monkeypatch):
    worker(monkeypatch)
    record = d.record_delegation
    parent = store.session("parent")
    original = parent.paths.lifecycle.read_bytes()

    def restore_before_append(handle, job_id, phase, data):
        if phase == "cleaned":
            parent.paths.lifecycle.write_bytes(original)
        return record(handle, job_id, phase, data)

    monkeypatch.setattr(d, "record_delegation", restore_before_append)
    result = d.run_job(job[0], store)
    assert result.cleanup == "needs_attention"
    assert d.reconcile(store)["diagnostics"][0]["category"] == "missing_finished"
    assert parent.paths.lifecycle.read_bytes() == original


def test_refresh_failure_after_durable_cleanup_cannot_downgrade_history(store, job, monkeypatch):
    from claudna.session_store import store as storage

    worker(monkeypatch)
    refresh = storage.refresh

    def fail_projection(paths, event, **kwargs):
        if event["data"].get("phase") == "cleaned":
            raise OSError("projection failed after durable append")
        return refresh(paths, event, **kwargs)

    monkeypatch.setattr(storage, "refresh", fail_projection)
    result = d.run_job(job[0], store)
    assert result.outcome == "completed"
    parent = store.session("parent")
    events = [e["data"] for e in load_lifecycle(parent.paths).events if e["kind"] == "delegation.updated"]
    assert [e["phase"] for e in events] == ["started", "finished", "cleaned"]
    # Older launchers could append a redundant pending event after this failure.
    parent.append("delegation.updated", {**events[-1], "phase": "cleanup_pending", "cleanup": "pending"})
    assert d.reconcile(store) == {"outcome": "idle"}
    assert readers.show(store, "parent")["delegations"][0]["cleanup"] == "complete"


def test_inspection_reads_each_captured_parent_once(store, job, monkeypatch):
    worker(monkeypatch)
    for _ in range(3):
        assert d.run_job(job[0], store).cleanup == "complete"
    loads = []

    def counted(paths):
        loads.append(paths.sid)
        return load_lifecycle(paths)

    monkeypatch.setattr(d, "load_lifecycle", counted)
    assert d.reconcile(store, dry_run=True) == {"outcome": "idle"}
    assert loads == ["parent"]

    # A surviving pointer must not require a second index for the same parent.
    path = next(store.session("parent").paths.delegation.glob("*.json"))
    atomic_write_json(store.root / "delegation/active.json", d._pointer(json.loads(path.read_text())))
    loads.clear()
    assert d.reconcile(store, dry_run=True)["diagnostics"][0]["category"] == "terminal_pointer"
    assert loads == ["parent"]


def test_clear_interrupted_before_unlink_then_parent_recaptured(store, monkeypatch):
    state = dict(version=1, parent_sid="old", parent_provider="claude", provider="codex", job_id="past",
                 cwd="/work", base="0" * 40, phase="finished", outcome="completed", child_sid="native",
                 exit_code=0, coordination_cleared=False)
    active, payload = _write_active_payload(store, state)
    with monkeypatch.context() as patch:
        patch.setattr(d, "_clear_pointer", lambda *_: False)
        assert d.reconcile(store)["outcome"] == "needs_attention"
    assert json.loads(payload.read_text())["coordination_cleared"] and active.exists()
    parent = store.session("old")
    parent.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=None)
    before = parent.paths.lifecycle.read_bytes(), payload.read_bytes()
    assert d.reconcile(store, dry_run=True)["diagnostics"][0]["category"] == "missing_finished"
    assert active.exists()
    assert d.reconcile(store)["outcome"] == "cleaned"
    assert not active.exists()
    assert d.reconcile(store)["outcome"] == "idle"
    assert before == (parent.paths.lifecycle.read_bytes(), payload.read_bytes())


def test_restore_between_inspection_and_unlink_never_recreates_finish(store, job, monkeypatch):
    parent = store.session("parent")
    before = parent.paths.lifecycle.read_bytes()
    worker(monkeypatch)
    result = d.run_job(job[0], store)
    state = json.loads(parent.paths.delegation_record(result.job_id).read_text())
    atomic_write_json(store.root / "delegation/active.json", d._pointer(state))
    scan = d._recover_cleared_payloads

    def restore(*args, **kwargs):
        report = scan(*args, **kwargs)
        parent.paths.lifecycle.write_bytes(before)
        return report

    monkeypatch.setattr(d, "_recover_cleared_payloads", restore)
    assert d.reconcile(store)["outcome"] == "cleaned"
    assert parent.paths.lifecycle.read_bytes() == before


def test_changed_provider_cannot_receive_a_delegation_link(store, job, monkeypatch):
    parent = store.session("parent")
    before = parent.paths.lifecycle.read_bytes()
    changed = before.replace(b'"claude"', b'"codex"')
    assert changed != before
    worker(monkeypatch)
    link = d.SessionHandle.link_child

    def restore(handle, *args, **kwargs):
        parent.paths.lifecycle.write_bytes(changed)
        return link(handle, *args, **kwargs)

    monkeypatch.setattr(d.SessionHandle, "link_child", restore)
    assert d.run_job(job[0], store).cleanup == "needs_attention"
    assert parent.paths.lifecycle.read_bytes() == changed
    assert (store.root / "delegation/active.json").exists()


def test_duplicate_historical_ownership_blocks_before_cleanup(store, job, monkeypatch):
    other = _codex_parent(store, monkeypatch)
    for parent, provider, worker_cli in ((other, "codex", "claude"), (store.session("parent"), "claude", "codex")):
        state = dict(version=1, parent_sid=parent.sid, parent_provider=provider, provider=worker_cli, job_id="same",
                     cwd="/work", base="0" * 40, phase="finished", outcome="completed", child_sid="child",
                     exit_code=0, coordination_cleared=True)
        ensure_dir(parent.paths.delegation)
        atomic_write_json(parent.paths.delegation_record("same"), state)
        d.record_delegation(parent, "same", "finished", d._data(state))
    assert _other_preflight(store)["reason"] == "ownership_conflict"
    assert d.reconcile(store)["category"] == "ownership_conflict"
    assert d.run_job(job[0], store).outcome == "needs_attention"
    for sid in (other.sid, "parent"):
        assert readers.show(store, sid)["delegations"][0]["cleanup"] == "pending"


@pytest.mark.parametrize("damage", ["missing_opening", "denials"])
def test_inspection_rejects_partial_or_mismatched_finish_before_any_replay(store, job, monkeypatch, damage):
    _codex_parent(store, monkeypatch)
    parent = store.session("parent")
    ensure_dir(parent.paths.delegation)
    for job_id in ("a", "b"):
        state = dict(version=1, parent_sid=parent.sid, parent_provider="claude", provider="codex", job_id=job_id,
                     cwd="/work", base="0" * 40, phase="finished", outcome="completed", child_sid="child",
                     exit_code=0, coordination_cleared=True)
        atomic_write_json(parent.paths.delegation_record(job_id), state)
        data = d._data(state)
        if job_id == "b" and damage == "denials":
            data["permission_denials"] = 1
        d.record_delegation(parent, job_id, "finished", data)
    parent.close_session("other")
    if damage == "missing_opening":
        parent.paths.lifecycle.write_bytes(parent.paths.lifecycle.read_bytes().split(b"\n", 1)[1])
    before = parent.paths.lifecycle.read_bytes()
    assert _other_preflight(store)["reason"] == "history_conflict"
    assert d.reconcile(store)["category"] == "history_conflict"
    with pytest.raises(d.StoreError):
        d.record_delegation(parent, "b", "cleaned", d._data(state, cleanup="complete"))
    assert parent.paths.lifecycle.read_bytes() == before


@pytest.mark.parametrize("retained", ["absent", "pending", "complete"])
@pytest.mark.parametrize("observation", [
    dict(outcome="incomplete", exit_code=None, child_sid=None, observation_error="wait failed"),
    dict(outcome="cancelled", exit_code=17, child_sid="child", observation_error="cancel denied", permission_denials=0),
])
def test_older_operator_termination_receipts_remain_incomplete(store, job, retained, observation):
    parent = store.session("parent")
    state = dict(version=1, parent_sid=parent.sid, parent_provider="claude", provider="codex", job_id="old",
                 cwd="/work", base="0" * 40, phase="recovered", recovery_evidence="private termination receipt",
                 coordination_cleared=True, **observation)
    ensure_dir(parent.paths.delegation)
    payload = parent.paths.delegation_record("old")
    atomic_write_json(payload, state)
    for phase in {"pending": ["cleanup_pending"], "complete": ["cleanup_pending", "cleaned"], "absent": []}[retained]:
        data = d._data(state, cleanup="complete" if phase == "cleaned" else "pending",
                       summary="Operator-verified termination: private termination receipt")
        parent.append("delegation.updated", {**data, "job_id": "old", "phase": phase})
    before = parent.paths.lifecycle.read_bytes(), payload.read_bytes()
    for dry_run in (True, False):
        report = d.reconcile(store, dry_run=dry_run)
        assert report["outcome"] == "idle"
        category = "operator_cleanup_pending" if retained == "pending" else "operator_recovered"
        assert report["diagnostics"][0]["category"] == category
        assert "private termination receipt" not in json.dumps(report)
        assert observation["observation_error"] not in json.dumps(report)
    with pytest.raises(d.DelegationError):
        d.settle(store, parent.sid, "old", "accepted", "no native finish")
    assert before == (parent.paths.lifecycle.read_bytes(), payload.read_bytes())
    active = ensure_dir(store.root / "delegation") / "active.json"
    atomic_write_json(active, d._pointer(state))
    assert d.reconcile(store)["category"] == "operator_cleanup_pending"
    assert active.exists() and before == (parent.paths.lifecycle.read_bytes(), payload.read_bytes())


@pytest.mark.parametrize("changes", [
    {"outcome": "completed", "exit_code": 1}, {"outcome": "completed", "exit_code": None},
    {"phase": "running"}, {"phase": "unresolved"}, {"coordination_cleared": False},
    {"parent_sid": "wrong"}, {"permission_denials": True}, {"exit_code": False},
    {"recovery_evidence": "incompatible phase"},
    {"phase": "recovered", "outcome": "incomplete", "exit_code": None, "recovery_evidence": " "},
    {"phase": "recovered", "outcome": "incomplete", "exit_code": None, "recovery_evidence": "x" * 970},
    {"phase": "recovered", "outcome": "incomplete", "exit_code": None},
    {"phase": "recovered", "recovery_evidence": "no proof of completion"},
])
def test_untrusted_history_blocks_even_with_an_unrelated_terminal_pointer(store, job, monkeypatch, changes):
    _codex_parent(store, monkeypatch)
    state = dict(version=1, parent_sid="parent", parent_provider="claude", provider="codex", job_id="old",
                 cwd="/old", base="0" * 40, phase="finished", outcome="completed", child_sid=None,
                 exit_code=0, coordination_cleared=True)
    active, _ = _write_active_payload(store, {**state, "job_id": "new", "coordination_cleared": False})
    payload = store.session("parent").paths.delegation_record("old")
    atomic_write_json(payload, {**state, **changes})
    before = active.read_bytes(), payload.read_bytes()
    monkeypatch.setattr(d, "native_command", lambda *_: pytest.fail("unresolved orphan"))
    check = _other_preflight(store)
    assert check["outcome"] == "blocked" and check["coordination"]["job_id"] == "old"
    assert d.run_job(job[0], store).outcome == "needs_attention"
    assert (active.read_bytes(), payload.read_bytes()) == before


@pytest.mark.parametrize("phase", ["started", "link", "finished", "cleaned", "accepted", "duplicate"])
def test_contradictory_history_does_not_authorize_mutation(store, job, monkeypatch, phase):
    worker(monkeypatch)
    first = d.run_job(job[0], store)
    d.settle(store, "parent", first.job_id, "accepted", "checked")
    parent = store.session("parent")
    events = load_lifecycle(parent.paths).events
    if phase == "duplicate":
        events.append(next(e for e in events if e["data"].get("phase") == "finished"))
    else:
        data = next(e["data"] for e in events if e["data"].get("job_id") == first.job_id
                    and e["data"].get("phase", "link") == phase)
        data["child_sid"] = "different"
    parent.paths.lifecycle.write_text("".join(json.dumps(e) + "\n" for e in events))
    before = parent.paths.lifecycle.read_bytes()
    monkeypatch.setattr(d, "_observe", lambda *_: pytest.fail("contradictory evidence"))
    assert d.run_job(job[0], store).coordination["category"] == "history_conflict"
    assert parent.paths.lifecycle.read_bytes() == before


def test_terminal_provider_mismatch_keeps_pointer_and_payload(store):
    store.session("parent").open_session("startup", actor=ACTOR, origin=ORIGIN,
                                         transcript_path=None, agent_cli="claude")
    state = {"version": 1, "job_id": "job-provider", "parent_sid": "parent",
             "parent_provider": "codex", "provider": "claude", "cwd": "/work", "base": "0" * 40,
             "phase": "finished", "outcome": "completed", "child_sid": None, "exit_code": 0,
             "coordination_cleared": False}
    active, payload = _write_active_payload(store, state)
    report = d.reconcile(store)
    assert report["outcome"] == "needs_attention"
    assert active.exists() and payload.exists()


def test_corrupt_parent_lifecycle_keeps_terminal_evidence(store):
    state = {"version": 1, "job_id": "job-corrupt-parent", "parent_sid": "parent",
             "parent_provider": "claude", "provider": "codex", "cwd": "/work", "base": "0" * 40,
             "phase": "finished", "outcome": "completed", "child_sid": None, "exit_code": 0,
             "coordination_cleared": False}
    active, payload = _write_active_payload(store, state)
    with store.session("parent").paths.lifecycle.open("a") as lifecycle:
        lifecycle.write("torn lifecycle record\n")
    assert d.reconcile(store)["outcome"] == "needs_attention"
    assert active.exists() and payload.exists()


def test_legacy_full_and_unknown_records_are_read_only_and_never_relaunched(store, job, monkeypatch):
    root = ensure_dir(store.root / "delegation")
    legacy = {"job_id": "legacy", "parent_sid": "parent", "parent_provider": "claude",
              "provider": "codex", "phase": "running", "outcome": "incomplete"}
    atomic_write_json(root / "active.json", legacy)
    before = (root / "active.json").read_bytes()
    monkeypatch.setattr(d, "native_command", lambda request: pytest.fail("must not launch"))
    assert d.reconcile(store)["outcome"] == "needs_attention"
    assert (root / "active.json").read_bytes() == before
    assert d.run_job(job[0], store).outcome == "needs_attention"


def test_known_terminal_legacy_record_cleans_against_captured_history_once(store, job):
    legacy = {"job_id": "00000000-0000-4000-8000-000000000001", "parent_sid": "parent",
              "parent_provider": "claude", "provider": "codex", "cwd": str(job[1]), "base": "0" * 40,
              "phase": "finished", "outcome": "completed", "child_sid": None, "exit_code": 0,
              "permission_denials": 0}
    active = ensure_dir(store.root / "delegation") / "active.json"
    atomic_write_json(active, legacy, durable=True)

    assert d.reconcile(store)["outcome"] == "cleaned"
    assert not active.exists()
    events = [event for event in load_lifecycle(store.session("parent").paths).events
              if event["kind"] == "delegation.updated" and event["data"]["job_id"] == legacy["job_id"]]
    assert [event["data"]["phase"] for event in events] == ["finished", "cleaned"]
    assert d.reconcile(store)["outcome"] == "idle"
    assert len([event for event in load_lifecycle(store.session("parent").paths).events
                if event["kind"] == "delegation.updated" and event["data"]["job_id"] == legacy["job_id"]]) == 2


def test_legacy_cleaned_write_failure_retains_terminal_retry_authority(store, job, monkeypatch):
    legacy = {"job_id": "00000000-0000-4000-8000-000000000004", "parent_sid": "parent",
              "parent_provider": "claude", "provider": "codex", "cwd": str(job[1]), "base": "0" * 40,
              "phase": "finished", "outcome": "completed", "child_sid": None, "exit_code": 0,
              "permission_denials": 0}
    active = ensure_dir(store.root / "delegation") / "active.json"
    atomic_write_json(active, legacy, durable=True)
    before = active.read_bytes()
    record = d.record_delegation

    def fail_cleaned(parent, job_id, phase, data):
        if phase == "cleaned":
            raise OSError("injected cleaned write failure")
        return record(parent, job_id, phase, data)

    monkeypatch.setattr(d, "record_delegation", fail_cleaned)
    assert d.reconcile(store)["outcome"] == "cleanup_pending"
    assert active.read_bytes() == before
    events = [event for event in load_lifecycle(store.session("parent").paths).events
              if event["kind"] == "delegation.updated" and event["data"]["job_id"] == legacy["job_id"]]
    assert [event["data"]["phase"] for event in events] == ["finished"]

    monkeypatch.setattr(d, "record_delegation", record)
    assert d.reconcile(store)["outcome"] == "cleaned"
    assert not active.exists()
    events = [event for event in load_lifecycle(store.session("parent").paths).events
              if event["kind"] == "delegation.updated" and event["data"]["job_id"] == legacy["job_id"]]
    assert [event["data"]["phase"] for event in events] == ["finished", "cleaned"]
    assert d.reconcile(store)["outcome"] == "idle"


def test_legacy_unlink_failure_keeps_record_and_does_not_launch(store, job, monkeypatch):
    from pathlib import Path

    legacy = {"job_id": "00000000-0000-4000-8000-000000000005", "parent_sid": "parent",
              "parent_provider": "claude", "provider": "codex", "cwd": str(job[1]), "base": "0" * 40,
              "phase": "finished", "outcome": "completed", "child_sid": None, "exit_code": 0,
              "permission_denials": 0}
    active = ensure_dir(store.root / "delegation") / "active.json"
    atomic_write_json(active, legacy, durable=True)
    before = active.read_bytes()
    original_unlink = Path.unlink

    def fail_active(path, *args, **kwargs):
        if path == active:
            raise OSError("injected active unlink failure")
        return original_unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", fail_active)
        patch.setattr(d, "native_command", lambda request: pytest.fail("must not relaunch"))
        assert d.reconcile(store)["outcome"] == "cleanup_pending"
        assert d.run_job(job[0], store).outcome == "cleanup_pending"
    assert active.read_bytes() == before
    monkeypatch.setattr(d, "native_command", lambda request: pytest.fail("must not relaunch"))
    assert d.reconcile(store)["outcome"] == "cleaned"
    events = [event for event in load_lifecycle(store.session("parent").paths).events
              if event["kind"] == "delegation.updated" and event["data"]["job_id"] == legacy["job_id"]]
    assert [event["data"]["phase"] for event in events] == ["finished", "cleaned"]
    assert d.reconcile(store)["outcome"] == "idle"


def test_known_terminal_legacy_record_with_absent_parent_clears_without_history(store):
    legacy = {"job_id": "00000000-0000-4000-8000-000000000002", "parent_sid": "retired-parent",
              "parent_provider": "claude", "provider": "codex", "cwd": "/work", "base": "0" * 40,
              "phase": "finished", "outcome": "failed", "child_sid": None, "exit_code": 1,
              "permission_denials": 0}
    active = ensure_dir(store.root / "delegation") / "active.json"
    atomic_write_json(active, legacy, durable=True)

    report = d.reconcile(store)
    assert report["outcome"] == "cleaned" and report["warning"]
    assert not active.exists()
    assert not store.session("retired-parent").exists()
    assert d.reconcile(store)["outcome"] == "idle"


def test_known_terminal_legacy_provider_mismatch_is_preserved(store, job):
    legacy = {"job_id": "00000000-0000-4000-8000-000000000003", "parent_sid": "parent",
              "parent_provider": "codex", "provider": "claude", "cwd": str(job[1]), "base": "0" * 40,
              "phase": "finished", "outcome": "completed", "child_sid": None, "exit_code": 0,
              "permission_denials": 0}
    active = ensure_dir(store.root / "delegation") / "active.json"
    atomic_write_json(active, legacy, durable=True)
    before = active.read_bytes()

    assert d.reconcile(store)["outcome"] == "needs_attention"
    assert active.read_bytes() == before


@pytest.mark.parametrize("scope", [{}, {"owned_paths": []}])
def test_consult_requires_paths_even_when_named_in_task(job, blocked_request, scope):
    payload = asdict(replace(job[0], read_only=True, task="Suggest simplifications in code.txt"))
    del payload["owned_paths"]
    assert "owned" in blocked_request({**payload, **scope})


def test_documented_consult_keeps_mixed_findings_separate_from_acceptance(store, job, monkeypatch, run_request):
    skill = (Path(__file__).parents[1] / "skills/delegate/SKILL.md").read_text()
    run = json.loads(skill.split("<<'CLAUDNA_DELEGATE_JSON'\n")[1].splitlines()[0])
    settle = json.loads(skill.split("<<'CLAUDNA_DELEGATE_EVIDENCE'\n")[1].splitlines()[0])
    parent = _codex_parent(store, monkeypatch)
    monkeypatch.setenv("CODEX_THREAD_ID", parent.sid)
    run.update(parent_sid=parent.sid, cwd=str(job[1]))
    req = d.Request(**run)
    assert req.read_only and req.model == "sonnet" and req.native_simplify is None
    assert set(req.owned_paths) == {"src/csv.py", "tests/test_csv.py"}
    assert "Read,Glob,Grep" in d.native_command(req)

    mixed = "A. Combine the empty-field guards. B. Drop quote escaping. Cleanup complete."
    worker(monkeypatch, final=[{"type": "result", "subtype": "success", "is_error": False,
                               "session_id": "child", "result": mixed, "permission_denials": []}])
    code, result = run_request(run)
    assert code == 0 and result["summary"] == mixed and "native_simplify" not in result
    settle.update(parent_sid=parent.sid, job_id=result["job_id"])
    with pytest.raises(d.DelegationError):
        d.settle(store, **{**settle, "evidence": ""})
    assert "decision" not in readers.show(store, parent.sid)["delegations"][0]
    d.settle(store, **settle)
    decision = readers.show(store, parent.sid)["delegations"][0]
    assert decision["decision"] == "accepted" and decision["cleanup"] == "complete"
    assert "Verified A only" in decision["evidence"] and "Excluded B" in decision["evidence"]


def test_generic_cleanup_never_enables_native_procedure(job, monkeypatch):
    req = replace(job[0], parent_provider="codex", provider="claude", task="/simplify", model="sonnet")
    monkeypatch.setattr(d.shutil, "which", lambda name: "/native/" + name)
    assert "stream-json" not in d.native_command(req)
    assert d.worker_prompt(req).startswith("Bounded task.")
    assert "No subagents" in d.worker_prompt(req)


@pytest.mark.parametrize("bad", ["empty", "stale", "mismatch", "provider", "model", "read_only", "paths", "space"])
def test_native_simplification_rejects_before_launch(job, store, blocked_request, bad, monkeypatch):
    request, work = job
    store.session("owner").open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=None,
                                        agent_cli="codex")
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=work, text=True).strip()

    base = git("rev-parse", "HEAD")
    if bad == "space":
        (work / " code.txt").write_text("after")
        git("add", " code.txt")
    else:
        (work / "code.txt").write_text("after")
    git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-am", "change")
    head = git("rev-parse", "HEAD")
    req = replace(request, parent_sid="owner", parent_provider="codex", provider="claude",
                  model="sonnet", native_simplify={"base": base, "head": head})
    changes = {
        "empty": {"native_simplify": {"base": head, "head": head}},
        "stale": {"native_simplify": {"base": base, "head": base}},
        "mismatch": {"native_simplify": {"base": "HEAD~1", "head": head}},
        "provider": {"provider": "codex", "parent_provider": "claude", "parent_sid": "parent"},
        "model": {"model": "other"},
        "read_only": {"read_only": True},
        "paths": {"owned_paths": ["missing.txt"]},
        "space": {},
    }
    if bad != "provider":
        monkeypatch.setenv("CODEX_THREAD_ID", "owner")
    assert "native" in blocked_request(replace(req, **changes[bad])).lower()
