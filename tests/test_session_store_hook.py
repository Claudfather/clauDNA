"""Tests for the session store's hook adapter (lib/claudna/session_store/boundaries.py)
and its wrapper (plugin-hooks/session-store.sh) — spec §4.2 and §4.4.

What these guard:

* **The boundary table.** SessionStart opens a session and a segment at the
  transcript's size; PreCompact seals it; SessionStart(compact) opens the next
  segment where the seal ended; SessionEnd seals and closes; a resume reopens.
* **R-record's invariants.** The wrapper always exits 0 and prints nothing; it
  is silent in clauDNA's children, when switched off, and for a nested child
  that inherited its parent's session id; failures land in the error log.
* **Durability.** Lifecycle events are fsynced; activity lines are not.
"""

from __future__ import annotations

import json
import os
import random
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "lib"))

import claudna.session_store.store as store_module  # noqa: E402
from claudna.session_store import boundaries, harvest, paths, schema  # noqa: E402
from claudna.session_store.cli import run_hook  # noqa: E402
from claudna.session_store.fsio import append_jsonl  # noqa: E402

WRAPPER = REPO_ROOT / "plugin-hooks" / "session-store.sh"
HOOKS_JSON = REPO_ROOT / "plugin-hooks" / "hooks.json"
SID = "3fbbf216-f848-4d8b-b5b5-7839fc98b820"
CLI_ENV = {"CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDNA_HARVEST": "1"}  # opted in: summaries have a reader


@pytest.fixture
def transcript(tmp_path: Path) -> Path:
    path = tmp_path / "transcript.jsonl"
    path.write_bytes(b"x" * 100)
    return path


@pytest.fixture(autouse=True)
def spawned(monkeypatch) -> list[tuple[str, int]]:
    """Tests never start a real summarizer: each spawn is recorded instead."""
    calls: list[tuple[str, int]] = []
    monkeypatch.setattr(boundaries, "spawn_summarizer", lambda handle, index, env: calls.append((handle.sid, index)))
    monkeypatch.setattr(boundaries, "spawn_harvest", lambda root, env: pytest.fail("unexpected harvest spawn"))
    monkeypatch.setattr(harvest, "is_due", lambda root, env: False)  # whatever this machine has installed
    monkeypatch.setattr(boundaries, "spawn_sweep", lambda root, env: None)  # tested in test_session_store_unclosed
    return calls


def fire(store, event: str, transcript: Path, env=CLI_ENV, **fields) -> str:
    payload = {"session_id": SID, "transcript_path": str(transcript), "cwd": str(transcript.parent),
               "hook_event_name": event, **fields}
    return boundaries.handle(event, payload, store=store, env=env)


def grow(transcript: Path, n: int) -> None:
    with transcript.open("ab") as fh:
        fh.write(b"y" * n)


def session(store) -> dict:
    return json.loads(store.session(SID).paths.session_json.read_text())


def segment(store, index: int) -> dict:
    return json.loads(store.session(SID).paths.segment(index).segment_json.read_text())


# ── the boundary table ───────────────────────────────────────────────────────


class TestEntrypoint:
    @pytest.mark.parametrize("source", ["startup", "clear", "resume", "fork"])
    def test_an_opening_session_start_writes_the_record(self, store, transcript, source):
        fire(store, "SessionStart", transcript, source=source)
        path = store.root / "entrypoint.json"
        doc = json.loads(path.read_text())
        assert schema.validate(doc, schema.load("entrypoint")) == []
        assert doc["entrypoint"] == str(Path(boundaries.__file__).resolve().parent)
        assert doc["plugin_root"] == str(REPO_ROOT)
        assert doc["plugin_version"] == json.loads((REPO_ROOT / ".claude-plugin/plugin.json").read_text())["version"]
        assert doc["agent_cli"] == "claude" and doc["python"] == sys.executable
        assert path.stat().st_mode & 0o777 == 0o600

    def test_the_record_is_rewritten_on_every_opening_start_and_never_on_compact(self, store, transcript):
        fire(store, "SessionStart", transcript, source="startup")
        path = store.root / "entrypoint.json"
        path.write_text('{"stale": true}')
        fire(store, "PreCompact", transcript, trigger="auto")
        fire(store, "SessionStart", transcript, source="compact")
        assert json.loads(path.read_text()) == {"stale": True}
        fire(store, "SessionEnd", transcript, reason="other")
        fire(store, "SessionStart", transcript, source="resume")
        assert schema.validate(json.loads(path.read_text()), schema.load("entrypoint")) == []

    def test_the_recorded_entrypoint_runs_the_export_door(self, store, transcript):
        fire(store, "SessionStart", transcript, source="startup")
        doc = json.loads((store.root / "entrypoint.json").read_text())
        proc = subprocess.run([sys.executable, "-S", doc["entrypoint"], "export", "--consumer", "test", "--json",
                               "--root", str(store.root)], capture_output=True, text=True, timeout=10)
        assert proc.returncode == 0, proc.stderr
        assert json.loads(proc.stdout)["schema"] == "claudna.export/1"

    def test_a_missing_or_malformed_manifest_leaves_the_version_null(self, tmp_path, monkeypatch):
        package = tmp_path / "lib/claudna/session_store"
        package.mkdir(parents=True)
        monkeypatch.setattr(boundaries, "ENTRYPOINT", package)
        root = tmp_path / "state"
        for manifest in (None, "broken JSON", "[]", '{"version": 3}', '{"version": ""}'):
            if manifest is not None:
                path = tmp_path / ".claude-plugin/plugin.json"
                path.parent.mkdir(exist_ok=True)
                path.write_text(manifest)
            doc = json.loads(boundaries.write_entrypoint(root, agent_cli="claude").read_text())
            assert doc["plugin_version"] is None and doc["plugin_root"] == str(tmp_path)

    def test_an_unreadable_manifest_refreshes_the_record_with_a_null_version(self, store, monkeypatch):
        def unreadable(*args):
            raise PermissionError("manifest is unreadable")

        store.root.mkdir(exist_ok=True)
        (store.root / "entrypoint.json").write_text('{"stale": true}')
        monkeypatch.setattr(boundaries, "read_json", unreadable)
        doc = json.loads(boundaries.write_entrypoint(store.root, agent_cli="claude").read_text())
        assert doc["plugin_version"] is None
        assert schema.validate(doc, schema.load("entrypoint")) == []

    def test_a_failed_write_is_logged_and_the_session_is_still_open(self, store, transcript, monkeypatch):
        def fail(*args):
            raise OSError("entrypoint write failed")

        monkeypatch.setattr(boundaries, "atomic_write_json", fail)
        payload = {"session_id": SID, "transcript_path": str(transcript), "cwd": str(transcript.parent),
                   "source": "startup"}
        result = run_hook("SessionStart", json.dumps(payload), env={**CLI_ENV, "CLAUDNA_STATE_DIR": str(store.root)})
        assert result.startswith("error:")
        assert "entrypoint write failed" in (store.session(SID).paths.hooks / "errors.log").read_text()
        assert session(store)["status"] == "open" and store.session(SID).paths.segment(1).dir.is_dir()


class TestBoundaries:
    def test_a_session_start_opens_the_session_and_a_segment_at_the_transcripts_size(self, store, transcript):
        assert fire(store, "SessionStart", transcript, source="startup") == "session opened (startup)"
        s = session(store)
        assert (s["status"], s["opened_by"], s["actor"]["kind"], s["transcript_path"]) == \
            ("open", "startup", "interactive", str(transcript))
        assert segment(store, 1)["transcript"]["range"] == {"start": 100, "end": None}

    def test_a_compaction_seals_then_opens_the_next_segment_where_the_seal_ended(self, store, transcript):
        fire(store, "SessionStart", transcript, source="startup")
        grow(transcript, 50)
        assert fire(store, "PreCompact", transcript, trigger="auto") == "segment sealed"
        grow(transcript, 7)  # the compaction summary lands after the seal
        assert fire(store, "SessionStart", transcript, source="compact") == "segment opened (compact)"
        seg1, seg2 = segment(store, 1), segment(store, 2)
        assert (seg1["status"], seg1["sealed_by"], seg1["transcript"]["range"]) == \
            ("sealed", "precompact", {"start": 100, "end": 150})
        assert (seg2["opened_by"], seg2["transcript"]["range"]["start"]) == ("compact", 150)

    def test_each_seal_starts_the_summarizer_for_that_segment(self, store, transcript, spawned):
        fire(store, "SessionStart", transcript, source="startup")
        fire(store, "PreCompact", transcript, trigger="auto")
        fire(store, "SessionStart", transcript, source="compact")
        fire(store, "SessionEnd", transcript, reason="other")
        assert spawned == [(SID, 1), (SID, 2)]

    @pytest.mark.parametrize("env,reason", [({"CLAUDE_CODE_ENTRYPOINT": "sdk-cli", "CLAUDNA_HARVEST": "0"}, "disabled"),
                                            ({**CLI_ENV, "CLAUDNA_SESSION_SUMMARY": "0"}, "disabled")])
    def test_a_closed_summary_gate_is_recorded_by_the_hook_and_spawns_nothing(self, store, transcript, spawned,
                                                                             env, reason):
        fire(store, "SessionStart", transcript, env=env, source="startup")
        fire(store, "SessionEnd", transcript, env=env, reason="other")
        last = json.loads(store.session(SID).paths.lifecycle.read_text().splitlines()[-1])
        assert spawned == [] and (last["kind"], last["data"]) == ("summary.skipped", {"reason": reason})

    def test_a_session_start_starts_a_harvest_when_one_is_due(self, store, transcript, monkeypatch):
        harvests = []
        monkeypatch.setattr(harvest, "is_due", lambda root, env: True)
        monkeypatch.setattr(boundaries, "spawn_harvest", lambda root, env: harvests.append(root))
        fire(store, "SessionStart", transcript, source="startup")
        fire(store, "PreCompact", transcript, trigger="auto")
        fire(store, "SessionStart", transcript, source="compact")  # a compaction never starts one
        assert harvests == [store.root]

    def test_a_session_end_killed_before_projecting_leaves_the_log_closed(self, store, transcript, monkeypatch):
        """The seal and the close land in one write: a stop that kills SessionEnd after it can't strand them."""
        fire(store, "SessionStart", transcript, source="startup")
        grow(transcript, 20)

        def killed(*args, **kwargs):
            raise KeyboardInterrupt("the bot's stop killed the hook")

        real_refresh = store_module.refresh
        monkeypatch.setattr(store_module, "refresh", killed)
        with pytest.raises(KeyboardInterrupt):
            fire(store, "SessionEnd", transcript, reason="other")
        kinds = [json.loads(line)["kind"] for line in store.session(SID).paths.lifecycle.read_text().splitlines()]
        assert kinds[-2:] == ["segment.sealed", "session.closed"]
        monkeypatch.setattr(store_module, "refresh", real_refresh)
        assert fire(store, "SessionEnd", transcript, reason="other") == "ignored: no open session"

    def test_a_blocked_compaction_reseals_later(self, store, transcript):
        fire(store, "SessionStart", transcript, source="startup")
        fire(store, "PreCompact", transcript, trigger="manual")
        grow(transcript, 30)
        fire(store, "PreCompact", transcript, trigger="manual")
        assert segment(store, 1)["transcript"]["range"] == {"start": 100, "end": 130}

    def test_session_end_seals_and_closes_then_a_resume_reopens(self, store, transcript):
        fire(store, "SessionStart", transcript, source="startup")
        grow(transcript, 20)
        assert fire(store, "SessionEnd", transcript, reason="prompt_input_exit") == \
            "session closed (prompt_input_exit)"
        assert (session(store)["status"], segment(store, 1)["transcript"]["range"]["end"]) == ("closed", 120)
        assert fire(store, "SessionEnd", transcript, reason="other") == "ignored: no open session"
        grow(transcript, 5)
        fire(store, "SessionStart", transcript, source="resume")
        assert (session(store)["status"], segment(store, 2)["transcript"]["range"]["start"]) == ("open", 125)

    def test_a_segment_the_store_sealed_itself_is_still_summarized(self, store, transcript, spawned):
        fire(store, "SessionStart", transcript, source="startup")
        grow(transcript, 20)  # a crash: no SessionEnd, so segment 1 is still open
        fire(store, "SessionStart", transcript, source="resume")
        assert segment(store, 1)["status"] == "sealed" and (SID, 1) in spawned

    def test_an_unknown_close_reason_is_recorded_as_other(self, store, transcript):
        fire(store, "SessionStart", transcript, source="startup")
        fire(store, "SessionEnd", transcript, reason="bypass_permissions_disabled")
        assert session(store)["close_reason"] == "other"

    def test_a_missing_transcript_never_seals_before_the_start(self, store, transcript):
        fire(store, "SessionStart", transcript, source="startup")
        transcript.unlink()
        fire(store, "PreCompact", transcript, trigger="auto")
        assert segment(store, 1)["transcript"]["range"] == {"start": 100, "end": 100}

    def test_a_precompact_without_a_segment_records_nothing(self, store, transcript):
        assert fire(store, "PreCompact", transcript, trigger="auto") == "ignored: no open session"
        assert not store.session(SID).paths.lifecycle.exists()

    def test_a_fork_opens_a_session(self, store, transcript):
        fire(store, "SessionStart", transcript, source="fork")
        assert session(store)["opened_by"] == "fork"


class TestGuards:
    def test_clauDNAs_own_children_record_nothing(self, store, transcript):
        out = fire(store, "SessionStart", transcript, env={**CLI_ENV, "CLAUDNA_SESSION_CHILD": "1"}, source="startup")
        assert out == "ignored: clauDNA child" and not store.session(SID).exists()

    def test_a_nested_child_with_an_inherited_session_id_cannot_close_its_parent(self, store, transcript):
        fire(store, "SessionStart", transcript, source="startup")
        child = {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}
        assert fire(store, "SessionStart", transcript, env=child, source="startup").startswith("ignored: nested")
        assert fire(store, "SessionEnd", transcript, env=child, reason="other").startswith("ignored: nested")
        assert session(store)["status"] == "open" and store.session(SID).paths.segment_indices() == [1]

    @pytest.mark.parametrize("event,payload", [
        ("Stop", {"session_id": SID}),
        ("SessionStart", ["not", "an", "object"]),
        ("SessionStart", {"session_id": "../escape", "source": "startup"}),
        ("SessionStart", {"source": "startup"}),
        ("SessionStart", {"session_id": SID, "source": "teleport"}),
    ])
    def test_unknown_events_and_bad_payloads_are_ignored(self, store, event, payload):
        assert boundaries.handle(event, payload, store=store, env=CLI_ENV).startswith("ignored")
        assert not (store.root / "sessions").exists() or not any((store.root / "sessions").iterdir())


class TestActorAndOrigin:
    @pytest.mark.parametrize("env,kind", [
        ({"CLAUDE_CODE_ENTRYPOINT": "cli"}, "interactive"),
        ({"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}, "headless"),
        ({}, "interactive"),
        ({"CLAUDE_CODE_ENTRYPOINT": "sdk-cli", "BOT_ID": "astrid", "BOT_NAME": "Astrid", "FLEET_NAME": "ops"}, "bot"),
    ])
    def test_the_actor_comes_from_the_environment(self, env, kind):
        actor = boundaries.actor_from_env(env)
        assert actor["kind"] == kind
        if kind == "bot":
            assert (actor["bot_id"], actor["bot_name"], actor["fleet"]) == ("astrid", "Astrid", "ops")

    def test_the_origin_reads_the_branch_and_head_of_a_repo(self, tmp_path):
        repo = tmp_path / "repo"
        repo.mkdir()
        git = ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t"]
        subprocess.run([*git, "init", "-q", "-b", "trunk"], check=True)
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "c"], check=True)
        origin = boundaries.origin_from_cwd(str(repo))
        assert (origin["repo"], origin["branch"], len(origin["head"])) == ("repo", "trunk", 40)

    def test_a_repo_with_no_commits_yet_still_has_a_name(self, tmp_path):
        """A fresh ``git init``: HEAD can't resolve, but the repo is known (harvest scopes drafts to it)."""
        repo = tmp_path / "fresh"
        repo.mkdir()
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
        assert boundaries.origin_from_cwd(str(repo)) == {"cwd": str(repo), "repo": "fresh", "branch": None,
                                                         "head": None}

    def test_the_origin_outside_a_repo_has_no_branch(self, tmp_path):
        assert boundaries.origin_from_cwd(str(tmp_path)) == {"cwd": str(tmp_path), "repo": None,
                                                              "branch": None, "head": None}


class TestDurability:
    def test_lifecycle_events_are_fsynced_and_activity_lines_are_not(self, store, transcript, monkeypatch):
        fire(store, "SessionStart", transcript, source="startup")
        calls = []
        real = store_module.append_jsonl
        monkeypatch.setattr(store_module, "append_jsonl",
                            lambda path, record, *, durable=True: calls.append((path.name, durable))
                            or real(path, record, durable=durable))
        h = store.session(SID)
        h.append("prompt.submitted", {"prompt_id": None, "chars": 1})
        h.seal_segment(100, "precompact")
        assert calls == [("events.jsonl", False), ("lifecycle.jsonl", True)]

    def test_append_jsonl_can_skip_the_fsync(self, tmp_path, monkeypatch):
        monkeypatch.setattr(os, "fsync", lambda fd: pytest.fail("fsynced"))
        append_jsonl(tmp_path / "l.jsonl", {"k": 1}, durable=False)


# ── the CLI verb and the wrapper ─────────────────────────────────────────────


class TestRunHook:
    def test_attributable_failure_stays_with_native_owner(self, store, monkeypatch):
        def fail(*args, **kwargs):
            raise OSError("PRIVATE-COMMAND")

        monkeypatch.setattr(boundaries, "handle", fail)
        run_hook("PostToolUse", json.dumps({"session_id": SID}), env={"CLAUDNA_STATE_DIR": str(store.root)})
        owned = store.session(SID).paths.hooks / "errors.log"
        assert "PRIVATE-COMMAND" in owned.read_text()
        assert owned.stat().st_mode & 0o077 == 0
        assert not (store.root / "hooks").exists()
        assert not store.session(SID).paths.lifecycle.exists()

    def test_unattributed_failure_retains_only_fixed_classes(self, store, monkeypatch):
        def fail(*args, **kwargs):
            raise OSError("PRIVATE-COMMAND")

        monkeypatch.setattr(boundaries, "handle", fail)
        run_hook("PostToolUse", "{}", env={"CLAUDNA_STATE_DIR": str(store.root)})
        record = json.loads((store.root / "hooks/errors.log").read_text())
        assert record["code"] == "io" and record["count"] == 1
        assert "PRIVATE" not in json.dumps(record)
        assert "error" not in record and "where" not in record
        assert not (store.root / "sessions").exists()

    def test_a_store_failure_is_logged_and_never_raised(self, tmp_path, transcript):
        root = tmp_path / "state"
        root.mkdir()
        (root / "sessions").write_text("not a directory")
        payload = json.dumps({"session_id": SID, "transcript_path": str(transcript), "source": "startup"})
        out = run_hook("SessionStart", payload, env={"CLAUDNA_STATE_DIR": str(root), **CLI_ENV})
        assert out.startswith("error:")
        logged = [json.loads(line) for line in (root / "hooks" / "errors.log").read_text().splitlines()]
        assert logged[0]["event"] == "SessionStart" and "prompt" not in json.dumps(logged)

    def test_unparseable_input_is_logged(self, tmp_path):
        root = tmp_path / "state"
        assert run_hook("SessionStart", "{not json", env={"CLAUDNA_STATE_DIR": str(root)}).startswith("error:")
        assert (root / "hooks" / "errors.log").is_file()

    def test_a_failing_prompt_payload_never_reaches_the_log(self, tmp_path, transcript):
        root = tmp_path / "state"
        root.mkdir()
        (root / "sessions").write_text("not a directory")
        payload = json.dumps({"session_id": SID, "transcript_path": str(transcript), "source": "startup",
                              "prompt": "PROMPT-TEXT-THAT-MUST-NOT-BE-LOGGED"})
        assert run_hook("SessionStart", payload, env={"CLAUDNA_STATE_DIR": str(root), **CLI_ENV}).startswith("error:")
        assert "PROMPT-TEXT" not in (root / "hooks" / "errors.log").read_text()

    def test_invalid_utf8_on_stdin_is_logged_not_raised(self, tmp_path):
        root = tmp_path / "state"
        out = run_hook("SessionStart", b'{"session_id": "\xff"}', env={"CLAUDNA_STATE_DIR": str(root)})
        assert out.startswith("error: UnicodeDecodeError")
        assert json.loads((root / "hooks" / "errors.log").read_text())["code"] == "decode"

    def test_bootstrap_error_rotates_only_its_log_and_preserves_old_payload(self, tmp_path):
        from claudna.session_store.fsio import LOG_LIMIT

        root = tmp_path / "state"
        hooks = root / "hooks"
        hooks.mkdir(parents=True)
        for name in ("errors.log", "session-store.stderr"):
            (hooks / name).write_text("x" * (LOG_LIMIT + 1))
        run_hook("SessionStart", "{not json", env={"CLAUDNA_STATE_DIR": str(root)})
        assert (hooks / "errors.log.old").stat().st_size == LOG_LIMIT + 1
        assert (hooks / "errors.log").stat().st_size < 1024
        assert (hooks / "session-store.stderr").read_text() == "x" * (LOG_LIMIT + 1)
        assert not (hooks / "session-store.stderr.old").exists()


def run_wrapper(tmp_path: Path, event: str, payload: dict, extra_env: dict | None = None, cwd: Path | None = None):
    env = {"HOME": str(tmp_path / "home"), "PATH": os.environ["PATH"], "CLAUDNA_HARVEST": "0", **CLI_ENV,
           **(extra_env or {})}
    return subprocess.run(["bash", str(WRAPPER), event], input=json.dumps(payload), capture_output=True,
                          text=True, env=env, cwd=cwd or tmp_path, timeout=20)


class TestWrapper:
    @pytest.mark.parametrize("sid", ["truncated\n", "truncated\x00", "é", "a" * 129])
    def test_invalid_event_identity_cannot_be_trimmed_into_an_owner(self, tmp_path, transcript, sid):
        payload = {**self.payload(transcript), "session_id": sid}
        proc = run_wrapper(tmp_path, "SessionStart", payload)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")
        assert not (tmp_path / "home/.claudna/sessions").exists()

    def test_unowned_interpreter_failure_has_only_a_fixed_bootstrap_code(self, tmp_path):
        fake = tmp_path / "bin"
        fake.mkdir()
        (fake / "python3").write_text("#!/bin/sh\necho 'PRIVATE-BOOTSTRAP-PAYLOAD' >&2\nexit 1\n")
        (fake / "python3").chmod(0o755)
        proc = run_wrapper(tmp_path, "SessionStart", {}, {"PATH": f"{fake}:{os.environ['PATH']}"})
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")
        root = tmp_path / "home/.claudna"
        assert json.loads((root / "hooks/bootstrap.log").read_text()) == {
            "code": "session_store_runtime", "count": 1}
        assert not (root / "hooks/session-store.stderr").exists()
        assert not (root / "sessions").exists()

    def payload(self, transcript: Path) -> dict:
        return {"session_id": SID, "transcript_path": str(transcript), "cwd": str(transcript.parent),
                "source": "startup"}

    def test_it_records_prints_nothing_and_exits_0(self, tmp_path, transcript):
        proc = run_wrapper(tmp_path, "SessionStart", self.payload(transcript))
        assert (proc.returncode, proc.stdout) == (0, "")
        state = tmp_path / "home" / ".claudna"
        assert (state / "sessions" / SID / "seg-001").is_dir()
        doc = json.loads((state / "entrypoint.json").read_text())
        assert doc["entrypoint"] == str(REPO_ROOT / "lib/claudna/session_store")
        assert state.stat().st_mode & 0o077 == 0

    @pytest.mark.parametrize("env", [{"CLAUDNA_SESSION_STORE": "0"}, {"CLAUDNA_SESSION_CHILD": "1"},
                                     {"CLAUDNA_STATE_DIR": "relative/state"}])
    def test_it_is_silent_when_off_in_children_and_without_a_safe_root(self, tmp_path, transcript, env):
        proc = run_wrapper(tmp_path, "SessionStart", self.payload(transcript), env)
        assert (proc.returncode, proc.stdout) == (0, "")
        assert not (tmp_path / "home" / ".claudna" / "sessions").exists()
        assert not (tmp_path / "relative").exists()

    def test_a_project_module_named_like_the_stdlib_cannot_shadow_it(self, tmp_path, transcript):
        project = tmp_path / "project"
        project.mkdir()
        (project / "json.py").write_text("raise ImportError('the project shadowed the stdlib')\n")
        proc = run_wrapper(tmp_path, "SessionStart", self.payload(transcript), cwd=project)
        assert proc.returncode == 0
        assert (tmp_path / "home" / ".claudna" / "sessions" / SID).is_dir(), proc.stderr

    def test_a_python_that_cannot_start_is_logged_not_swallowed(self, tmp_path, transcript):
        fake = tmp_path / "bin"
        fake.mkdir()
        (fake / "python3").write_text("#!/bin/sh\necho 'ImportError: no module named claudna' >&2\nexit 1\n")
        (fake / "python3").chmod(0o755)
        proc = run_wrapper(tmp_path, "SessionStart", self.payload(transcript),
                           {"PATH": f"{fake}:{os.environ['PATH']}"})
        assert (proc.returncode, proc.stdout) == (0, "")
        assert "ImportError" in (tmp_path / "home" / ".claudna" / "sessions" / SID / "hooks" / "session-store.stderr").read_text()

    def test_the_wrapper_rotates_its_stderr_capture_even_when_python_cannot_start(self, tmp_path, transcript):
        fake = tmp_path / "bin"
        fake.mkdir()
        (fake / "python3").write_text("#!/bin/sh\necho 'ImportError: again' >&2\nexit 1\n")
        (fake / "python3").chmod(0o755)
        hooks = tmp_path / "home" / ".claudna" / "sessions" / SID / "hooks"
        hooks.mkdir(parents=True)
        (hooks / "session-store.stderr").write_text("x" * (1024 * 1024 + 1))
        run_wrapper(tmp_path, "SessionStart", self.payload(transcript), {"PATH": f"{fake}:{os.environ['PATH']}"})
        assert (hooks / "session-store.stderr.old").stat().st_size == 1024 * 1024 + 1
        assert (hooks / "session-store.stderr").read_text().strip() == "ImportError: again"

    def test_the_wrapper_limit_matches_the_python_one(self):
        from claudna.session_store.fsio import LOG_LIMIT

        assert f"-gt {LOG_LIMIT}" in WRAPPER.read_text()


STATE_DIR_SH = REPO_ROOT / "plugin-hooks" / "lib" / "state-dir.sh"


class TestStateRootParity:
    """plugin-hooks/lib/state-dir.sh and paths.state_root must agree on every absolute root."""

    @pytest.mark.parametrize(
        "override",
        [
            None, "/abs/state", "~/state", "~", "~someuser/state", "relative/state", "",
            # absolute but not canonical: Python's Path normalizes these, so the shell must too
            "/abs/state/", "/abs//state", "/abs/./state", "/abs/state/.", "~/state/", "//abs/state", "/",
            "/.", "/./", "//",
        ],
    )
    def test_bash_and_python_resolve_the_same_root(self, tmp_path, monkeypatch, override):
        monkeypatch.setenv("HOME", str(tmp_path))  # Path.expanduser reads the process's HOME
        env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"]}
        if override is not None:
            env["CLAUDNA_STATE_DIR"] = override
        bash = subprocess.run(["bash", "-c", f". {STATE_DIR_SH}; claudna_state_dir"], env=env,
                              capture_output=True, text=True, check=True).stdout
        try:
            python = str(paths.state_root(env))
        except ValueError:
            python = ""
        assert bash == python

    @pytest.mark.parametrize("home", ["/", "//", "///", "/h/", "/h//", "/h/."])
    @pytest.mark.parametrize("override", [None, "~", "~/state", "~//state", "~//"])
    def test_a_home_with_extra_slashes_spells_the_root_like_python(self, home, override):
        env = {"HOME": home, "PATH": os.environ["PATH"]}
        if override is not None:
            env["CLAUDNA_STATE_DIR"] = override
        bash = subprocess.run(["bash", "-c", f". {STATE_DIR_SH}; claudna_state_dir"], env=env,
                              capture_output=True, text=True, check=True).stdout
        try:
            python = str(paths.state_root(env))
        except ValueError:
            python = ""
        assert bash == python

    def test_bash_and_python_agree_over_a_generated_corpus_of_absolute_roots(self, tmp_path):
        """The hand list above is how the gap survived: quantify over generated spellings instead.
        Seeded, so a failure reproduces; one bash process handles the whole corpus."""
        rng = random.Random(20261113)
        pieces = ["", ".", "a", "b", "..", "a.b", "x y"]
        corpus = ["/", "//", "///x", "//x", "/.", "/./", "/a/..", "/a/../b", "/a//./b/"]
        for _ in range(200):
            body = "/".join(rng.choice(pieces) for _ in range(rng.randint(1, 6)))
            corpus.append("/" + body + rng.choice(["", "/", "/."]))
        env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"]}
        script = (
            f". {STATE_DIR_SH}; while IFS= read -r -d '' p; do "
            'CLAUDNA_STATE_DIR="$p" claudna_state_dir; printf "\\0"; done'
        )
        out = subprocess.run(
            ["bash", "-c", script], input="\0".join(corpus) + "\0", env=env, capture_output=True, text=True, check=True
        ).stdout
        bash_roots = out.split("\0")[:-1]
        assert len(bash_roots) == len(corpus)
        expected = [str(paths.state_root({**env, "CLAUDNA_STATE_DIR": spelling})) for spelling in corpus]
        assert [(c, got, want) for c, got, want in zip(corpus, bash_roots, expected) if got != want] == []

    @pytest.mark.parametrize("spelling", ["{tmp}/state/", "{tmp}/./state", "{tmp}//state"])
    def test_a_non_canonical_root_still_lets_a_hook_allocate_and_remove_its_scratch(self, tmp_path, spelling):
        """The consequence of the parity gap: auto-format.sh compares the Python-allocated scratch path with one
        built from the shell's spelling of the root. A mismatch skipped every formatter and orphaned the scratch."""
        from test_auto_format_hook import _bin_dir, _payload, _run, _shim, compact

        tools = _bin_dir(tmp_path, with_jq=True)
        _shim(tools, "prettier", '#!/bin/sh\nfor a in "$@"; do f=$a; done\nprintf "added\\n" >> "$f"\n')
        target = tmp_path / "notes.md"
        target.write_text("# notes\n")
        proc = _run(tmp_path, tools, compact(_payload(str(target))), CLAUDNA_STATE_DIR=spelling.format(tmp=tmp_path))
        assert proc.returncode == 0, proc.stderr
        assert "prettier changed" in proc.stdout  # the formatter ran: the scratch path was accepted
        assert target.read_text() == "# notes\nadded\n"
        scratch = tmp_path / "state" / "sessions" / "s-1" / "scratch"
        assert scratch.is_dir() and list(scratch.iterdir()) == []  # ...and its scratch was removed, not orphaned

    @pytest.mark.parametrize("sid", [SID, "a" * 128, "../escape", "é", "sid\n", ""])
    @pytest.mark.parametrize("override", [None, "/relocated/state", "/", "//"])
    def test_bash_session_path_matches_python_validation(self, tmp_path, sid, override):
        env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "SID": sid}
        if override is not None:
            env["CLAUDNA_STATE_DIR"] = override
        bash = subprocess.run(
            ["bash", "-c", f". {STATE_DIR_SH}; claudna_session_dir \"$SID\""],
            env=env, capture_output=True, text=True, check=True,
        ).stdout
        try:
            python = str(paths.session_paths(sid, root=Path(override) if override else tmp_path / ".claudna").dir)
        except ValueError:
            python = ""
        assert bash == python

    def test_missing_home_produces_no_default_state_or_session_path(self):
        env = {"PATH": os.environ["PATH"], "SID": SID}
        root = subprocess.run(
            ["bash", "-c", f". {STATE_DIR_SH}; claudna_state_dir"],
            env=env, capture_output=True, text=True, check=True,
        ).stdout
        session_dir = subprocess.run(
            ["bash", "-c", f". {STATE_DIR_SH}; claudna_session_dir \"$SID\""],
            env=env, capture_output=True, text=True, check=True,
        ).stdout
        assert root == session_dir == ""
        with pytest.raises(ValueError):
            paths.state_root(env)


class TestWiring:
    def test_claude_commands_preserve_package_roots_with_spaces(self):
        root = "/test/Plugin Cache/clauDNA"
        hooks = json.loads(HOOKS_JSON.read_text())["hooks"]
        for entries in hooks.values():
            for entry in entries:
                for handler in entry["hooks"]:
                    command = handler["command"]
                    executable, *args = shlex.split(command)
                    expected = executable.replace("${CLAUDE_PLUGIN_ROOT}", root)
                    assert expected.startswith(root + "/plugin-hooks/")
                    assert shlex.split(command.replace("${CLAUDE_PLUGIN_ROOT}", root)) == [expected, *args]

    def test_the_store_is_wired_for_its_three_events_and_session_end_has_a_timeout(self):
        hooks = json.loads(HOOKS_JSON.read_text())["hooks"]

        def store_hooks(event):
            return [h for entry in hooks.get(event, []) for h in entry["hooks"] if "session-store.sh" in h["command"]]

        for event in ("SessionStart", "PreCompact", "SessionEnd"):
            (h,) = store_hooks(event)
            assert h["command"].endswith(f"session-store.sh {event}")
            assert not h.get("async")  # a seal fixes a byte range: boundaries stay synchronous
        assert store_hooks("SessionEnd")[0]["timeout"] == 5
        wired = ("SessionStart", "PreCompact", "SessionEnd", "UserPromptSubmit", "PostToolUse", "PostToolUseFailure")
        assert not any(store_hooks(e) for e in hooks if e not in wired)

    def test_activity_hooks_are_async_and_matched(self):
        hooks = json.loads(HOOKS_JSON.read_text())["hooks"]
        for event, matcher in (("UserPromptSubmit", None), ("PostToolUse", "Skill"), ("PostToolUseFailure", None)):
            (entry,) = [e for e in hooks[event] if any("session-store.sh" in h["command"] for h in e["hooks"])]
            (h,) = [h for h in entry["hooks"] if "session-store.sh" in h["command"]]
            assert entry.get("matcher") == matcher
            assert h["command"].endswith(f"session-store.sh {event}") and h["async"] is True  # no prompt waits on it

    @pytest.mark.parametrize("event", ["PostToolUse", "PostToolUseFailure"])  # a failed Skill call fires the latter
    def test_telemetry_has_its_own_async_hook_on_skill_calls(self, event):
        hooks = json.loads(HOOKS_JSON.read_text())["hooks"][event]
        (h,) = [h for e in hooks if e.get("matcher") == "Skill" for h in e["hooks"] if "telemetry-emit.sh" in h["command"]]
        assert h["async"] is True

    def test_the_store_sees_every_session_start_source(self):
        entries = json.loads(HOOKS_JSON.read_text())["hooks"]["SessionStart"]
        (entry,) = [e for e in entries if any("session-store.sh" in h["command"] for h in e["hooks"])]
        assert "matcher" not in entry  # startup, resume, clear, compact and fork all matter


class TestLogsAreCapped:
    def test_a_log_past_the_limit_is_rotated_to_old(self, tmp_path):
        from claudna.session_store.fsio import cap_log

        log = tmp_path / "errors.log"
        log.write_text("x" * 20)
        assert cap_log(log, limit=10) == log and not log.exists()
        assert (tmp_path / "errors.log.old").read_text() == "x" * 20
        cap_log(log, limit=10)  # a missing log is fine

    def test_a_worker_spawn_rotates_its_stderr_log(self, tmp_path, monkeypatch):
        import subprocess as sp

        from claudna.session_store import boundaries
        from claudna.session_store.fsio import LOG_LIMIT

        monkeypatch.setattr(sp, "Popen", lambda *a, **k: None)
        hooks = tmp_path / "sessions" / SID / "hooks"
        hooks.mkdir(parents=True)
        (hooks / "summarizer.stderr").write_text("x" * (LOG_LIMIT + 1))
        boundaries.spawn_worker(tmp_path, ["summarize", SID, "1"], {}, log="summarizer.stderr", sid=SID)
        assert (hooks / "summarizer.stderr.old").stat().st_size == LOG_LIMIT + 1
        assert (hooks / "summarizer.stderr").stat().st_mode & 0o077 == 0
        assert not (tmp_path / "hooks").exists()

    def test_global_worker_failure_is_observed_without_captured_stderr(self, tmp_path, monkeypatch):
        import subprocess as sp

        script = tmp_path / "failed-worker.py"
        script.write_text("import sys\nprint('PRIVATE-WORKER-CONTENT', file=sys.stderr)\nsys.exit(1)\n")
        monkeypatch.setattr(boundaries, "ENTRYPOINT", script)
        original, children = sp.Popen, []

        def start(*args, **kwargs):
            proc = original(*args, **kwargs)
            children.append(proc)
            return proc

        monkeypatch.setattr(sp, "Popen", start)
        boundaries.spawn_worker(tmp_path / "state", ["harvest"], {}, log="harvest.stderr")
        children[0].wait(timeout=10)
        log = tmp_path / "state/hooks/harvest.stderr"
        assert json.loads(log.read_text()) == {"code": "worker_runtime", "count": 1}
        assert log.stat().st_mode & 0o077 == 0
        assert not (tmp_path / "state/sessions").exists()


def test_writable_runtime_and_delegate_entrypoints_create_no_bytecode(tmp_path):
    import shutil

    package = tmp_path / "package"
    # Source collection may have left ignored bytecode behind. A package copies
    # tracked source semantics, so exclude caches instead of treating them as
    # output from the writable entrypoint processes below.
    shutil.copytree(REPO_ROOT / "lib", package / "lib",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (package / "scripts").mkdir()
    for script in ("delegate.py", "skill-usefulness.py", "plugin_scope.py", "skill_discovery.py"):
        shutil.copyfile(REPO_ROOT / "scripts" / script, package / "scripts" / script)
    env = {"HOME": str(tmp_path / "private-home"), "TMPDIR": str(tmp_path), "PATH": os.environ["PATH"]}
    assert not list(package.rglob("__pycache__"))
    assert not list(package.rglob("*.pyc"))
    for entry in (package / "lib/claudna/session_store", package / "scripts/delegate.py",
                  package / "scripts/skill-usefulness.py"):
        # Directory execution caches __main__ before its code runs. Its public
        # launch contract requires -B; script entrypoints also protect imports.
        flags = ["-B"] if entry.is_dir() else []
        proc = subprocess.run([sys.executable, *flags, str(entry), "--help"],
                              env=env, capture_output=True, timeout=20)
        assert proc.returncode == 0, proc.stderr
    assert not list(package.rglob("__pycache__"))
    assert not list(package.rglob("*.pyc"))


# ── #373 review: M3 (nested children), M5 (spend), M2 (a closed end) ──────────


class TestNestedChildren:
    def env(self, entrypoint, pid):
        return {"CLAUDE_CODE_ENTRYPOINT": entrypoint, "CLAUDE_PID": str(pid), "CLAUDNA_HARVEST": "1"}

    def test_claude_codes_child_marker_is_not_a_nested_signal(self, store, transcript):
        """Claudlobby#2145 C11, 2026-10-05: every top-level hook also carries this marker."""
        env = {**self.env("cli", 100), "CLAUDE_CODE_CHILD_SESSION": "1"}
        assert fire(store, "SessionStart", transcript, env=env, source="startup") == "session opened (startup)"
        assert fire(store, "PreCompact", transcript, env=env, trigger="auto") == "segment sealed"
        assert fire(store, "SessionEnd", transcript, env=env, reason="other") == "session closed (other)"
        assert session(store)["status"] == "closed" and segment(store, 1)["sealed_by"] == "session_end"

    @pytest.mark.parametrize("entrypoint", ["claude-vscode", "claude-desktop", "sdk-cli"])
    def test_a_nested_child_under_any_entrypoint_cannot_touch_its_parent(self, store, transcript, entrypoint):
        parent, child = self.env(entrypoint, 100), self.env(entrypoint, 200)  # same entrypoint, other process
        fire(store, "SessionStart", transcript, env=parent, source="startup")
        assert fire(store, "SessionStart", transcript, env=child, source="startup").startswith("ignored: nested")
        assert fire(store, "PreCompact", transcript, env=child, trigger="auto").startswith("ignored: nested")
        assert fire(store, "SessionEnd", transcript, env=child, reason="other").startswith("ignored: nested")
        assert session(store)["status"] == "open" and store.session(SID).paths.segment_indices() == [1]
        assert fire(store, "SessionEnd", transcript, env=parent, reason="other") == "session closed (other)"

    def test_a_fresh_start_never_reopens_an_open_session_even_without_pids(self, store, transcript):
        fire(store, "SessionStart", transcript, env={"CLAUDE_CODE_ENTRYPOINT": "claude-vscode"}, source="startup")
        out = fire(store, "SessionStart", transcript, env={"CLAUDE_CODE_ENTRYPOINT": "claude-vscode"},
                   source="startup")
        assert out.startswith("ignored: nested") and store.session(SID).paths.segment_indices() == [1]

    def test_a_resume_from_another_process_reopens_a_session_a_crash_left_open(self, store, transcript):
        fire(store, "SessionStart", transcript, env=self.env("cli", 100), source="startup")
        assert fire(store, "SessionStart", transcript, env=self.env("cli", 300), source="resume") == \
            "session opened (resume)"
        assert session(store)["status"] == "open" and store.session(SID).paths.segment_indices() == [1, 2]

    @pytest.mark.parametrize("source", ["startup", "clear", "fork"])
    def test_a_child_outliving_its_parent_cannot_reopen_it(self, store, transcript, source):
        parent, child = self.env("cli", 100), self.env("sdk-cli", 200)
        fire(store, "SessionStart", transcript, env=parent, source="startup")
        fire(store, "SessionEnd", transcript, env=parent, reason="other")
        assert fire(store, "SessionStart", transcript, env=child, source=source).startswith("ignored: nested")
        assert session(store)["status"] == "closed" and store.session(SID).paths.segment_indices() == [1]

    def test_a_child_outliving_its_parent_cannot_reseal_it(self, store, transcript):
        parent, child = self.env("cli", 100), self.env("cli", 200)
        fire(store, "SessionStart", transcript, env=parent, source="startup")
        fire(store, "SessionEnd", transcript, env=parent, reason="other")
        sealed = len(store.session(SID).paths.lifecycle.read_text().splitlines())
        assert fire(store, "PreCompact", transcript, env=child, trigger="auto").startswith("ignored: nested")
        assert fire(store, "SessionStart", transcript, env=child, source="compact").startswith("ignored: nested")
        assert len(store.session(SID).paths.lifecycle.read_text().splitlines()) == sealed

    def test_a_closed_sessions_precompact_never_reseals_even_without_pids(self, store, transcript):
        fire(store, "SessionStart", transcript, source="startup")
        fire(store, "SessionEnd", transcript, reason="other")
        assert fire(store, "PreCompact", transcript, trigger="auto") == "ignored: no open session"

    def test_a_compaction_never_opens_a_segment_in_a_closed_session(self, store, transcript):
        fire(store, "SessionStart", transcript, source="startup")
        fire(store, "SessionEnd", transcript, reason="other")
        assert fire(store, "SessionStart", transcript, source="compact") == "ignored: no open session"
        assert store.session(SID).paths.segment_indices() == [1]

    def test_a_compaction_of_a_session_the_store_never_opened_makes_no_directory(self, store, transcript):
        assert fire(store, "SessionStart", transcript, source="compact") == "ignored: no open session"
        assert not store.session(SID).exists()

    def test_a_resume_of_a_closed_session_from_another_process_reopens_it(self, store, transcript):
        fire(store, "SessionStart", transcript, env=self.env("cli", 100), source="startup")
        fire(store, "SessionEnd", transcript, env=self.env("cli", 100), reason="other")
        assert fire(store, "SessionStart", transcript, env=self.env("cli", 300), source="resume") == \
            "session opened (resume)"
        assert fire(store, "SessionEnd", transcript, env=self.env("cli", 300), reason="other") == \
            "session closed (other)"

    def test_the_owning_claude_pid_is_recorded(self, store, transcript):
        fire(store, "SessionStart", transcript, env=self.env("cli", 4242), source="startup")
        opened = json.loads(store.session(SID).paths.lifecycle.read_text().splitlines()[0])
        assert opened["data"]["claude_pid"] == 4242

    def test_the_agent_cli_is_recorded_as_claude(self, store, transcript):
        fire(store, "SessionStart", transcript, env=self.env("cli", 4242), source="startup")
        opened = json.loads(store.session(SID).paths.lifecycle.read_text().splitlines()[0])
        assert opened["data"]["agent_cli"] == "claude"


class TestSpend:
    def test_a_blocked_compaction_is_summarized_once(self, store, transcript, spawned):
        """precompact-reflect.sh blocks the first attempt, so PreCompact fires twice; one summary."""
        fire(store, "SessionStart", transcript, source="startup")
        fire(store, "PreCompact", transcript, trigger="manual")  # blocked
        grow(transcript, 10)
        fire(store, "PreCompact", transcript, trigger="manual")  # allowed
        assert spawned == []  # nothing yet: the compaction hasn't happened
        fire(store, "SessionStart", transcript, source="compact")
        assert spawned == [(SID, 1)]

    @pytest.mark.parametrize("entrypoint", ["claude-code-github-action", "claude-in-slack", "sdk-ts"])
    def test_automation_entrypoints_are_headless(self, entrypoint):
        assert boundaries.actor_from_env({"CLAUDE_CODE_ENTRYPOINT": entrypoint})["kind"] == "headless"

    @pytest.mark.parametrize("entrypoint", ["cli", "claude-vscode", "claude-desktop"])
    def test_the_interactive_entrypoints(self, entrypoint):
        assert boundaries.actor_from_env({"CLAUDE_CODE_ENTRYPOINT": entrypoint})["kind"] == "interactive"

    @pytest.mark.parametrize("entrypoint", ["cli", "sdk-cli", "claude-in-slack"])
    def test_new_sessions_summarize_without_an_opt_in(self, store, transcript, spawned, entrypoint):
        env = {"CLAUDE_CODE_ENTRYPOINT": entrypoint}
        fire(store, "SessionStart", transcript, env=env, source="startup")
        fire(store, "SessionEnd", transcript, env=env, reason="other")
        assert spawned == [(SID, 1)]
        opened = json.loads(store.session(SID).paths.lifecycle.read_text().splitlines()[0])["data"]
        assert opened["harvest"]["enabled"] is False and opened["summary_enabled"] and opened["capture_prompts"]

    @pytest.mark.parametrize("value,enabled", [(None, False), ("0", False), ("", False), ("true", False), ("1", True)])
    def test_a_new_session_records_the_harvest_on_only_for_1(self, store, transcript, spawned, tmp_path,
                                                              value, enabled):
        env = {"CLAUDE_CODE_ENTRYPOINT": "cli", "PATH": str(tmp_path / "no-claudron")}
        if value is not None:
            env["CLAUDNA_HARVEST"] = value
        fire(store, "SessionStart", transcript, env=env, source="startup")
        opened = json.loads(store.session(SID).paths.lifecycle.read_text().splitlines()[0])["data"]
        assert opened["harvest"]["enabled"] is enabled and opened["summary_enabled"] is (value != "0")

    @pytest.mark.parametrize("value,enabled", [(None, True), ("0", False), ("1", True)])
    def test_a_resume_keeps_its_recorded_harvest_choice_unless_the_switch_is_set(self, store, transcript, spawned,
                                                                                tmp_path, value, enabled):
        from conftest import ACTOR, ORIGIN
        from claudna.session_store.project import session_facts, load_lifecycle

        handle = store.session(SID)
        handle.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=str(transcript),
                            harvest={"enabled": True, "vault": None})
        handle.open_segment("session_open", 0)
        env = {"PATH": str(tmp_path / "no-claudron")}
        if value is not None:
            env["CLAUDNA_HARVEST"] = value
        fire(store, "SessionStart", transcript, env=env, source="resume")
        assert session_facts(load_lifecycle(handle.paths).events).harvest["enabled"] is enabled

    def test_a_bot_with_the_harvest_off_and_summaries_on_still_summarizes(self, store, transcript, spawned, tmp_path):
        from claudna.session_store.project import load_lifecycle, session_facts, summary_gate

        env = {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli", "BOT_ID": "example-bot", "BOT_NAME": "Example",
               "FLEET_NAME": "example-fleet", "CLAUDNA_HARVEST": "0", "CLAUDNA_SESSION_SUMMARY": "1",
               "PATH": str(tmp_path / "no-claudron")}
        fire(store, "SessionStart", transcript, env=env, source="startup")
        fire(store, "SessionEnd", transcript, env=env, reason="other")
        assert spawned == [(SID, 1)]
        fire(store, "SessionStart", transcript, env=env, source="resume")  # a bot's restart resumes its session
        facts = session_facts(load_lifecycle(store.session(SID).paths).events)
        assert facts.actor["kind"] == "bot" and facts.harvest["enabled"] is False and facts.summary_enabled is True
        assert summary_gate(facts, env) is None and summary_gate(facts, {}) is None

    def test_recorded_opt_out_survives_resume_and_another_workers_environment(self, store, transcript, spawned):
        from claudna.session_store.project import session_facts, load_lifecycle, summary_gate

        env = {"CLAUDNA_HARVEST": "0", "CLAUDNA_SESSION_SUMMARY": "0", "CLAUDNA_CAPTURE_PROMPTS": "0"}
        fire(store, "SessionStart", transcript, env=env, source="startup")
        fire(store, "SessionEnd", transcript, env={}, reason="other")
        fire(store, "SessionStart", transcript, env={}, source="resume")
        facts = session_facts(load_lifecycle(store.session(SID).paths).events)
        assert facts.harvest["enabled"] is False and facts.capture_prompts is False
        assert summary_gate(facts, {"CLAUDNA_SESSION_SUMMARY": "1"}) == "disabled"
        assert spawned == []

    def test_upgrade_and_resume_does_not_opt_a_historical_session_in(self, store, transcript, spawned):
        from conftest import ACTOR, ORIGIN
        from claudna.session_store.project import session_facts, load_lifecycle

        handle = store.session(SID)
        handle.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=str(transcript),
                            harvest={"enabled": False, "vault": None})
        handle.open_segment("session_open", 0)
        fire(store, "SessionStart", transcript, env={}, source="resume")
        facts = session_facts(load_lifecycle(handle.paths).events)
        assert facts.harvest["enabled"] is False and facts.summary_enabled is False and spawned == []

    def test_a_failed_spawn_still_closes_the_session_and_is_recorded(self, store, transcript, monkeypatch):
        def broken(handle, index, env):
            raise OSError("fork failed")

        fire(store, "SessionStart", transcript, source="startup")
        payload = {"session_id": SID, "transcript_path": str(transcript), "reason": "other"}
        boundaries.handle("SessionEnd", payload, store=store, env=CLI_ENV, spawn=broken)
        kinds = [json.loads(line)["kind"] for line in store.session(SID).paths.lifecycle.read_text().splitlines()]
        assert kinds[-2:] == ["session.closed", "summary.failed"] and session(store)["status"] == "closed"


class TestPrivateVerb:
    def test_private_marks_and_clears(self, store, transcript):
        fire(store, "SessionStart", transcript, source="startup")
        cmd = [sys.executable, str(REPO_ROOT / "lib" / "claudna" / "session_store"), "private", SID,
               "--root", str(store.root)]
        assert subprocess.run(cmd, capture_output=True, text=True).returncode == 0
        assert session(store)["private"] is True
        subprocess.run([*cmd, "--off"], capture_output=True, text=True, check=True)
        assert session(store)["private"] is False
