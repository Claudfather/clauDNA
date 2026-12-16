"""Tests for the segment summarizer (lib/claudna/session_store/summarize.py) and the
transcript reader it feeds on (transcript.py) — spec §6.6 and §7.1.

What these guard:

* **What the model sees.** Only user and assistant prose inside the segment's
  byte range: no tool I/O, thinking, sidechains, injected context, or lines the
  range cuts.
* **The gates.** Private, disabled, headless and bot sessions, a missing
  transcript, and a slice with no user turn are recorded as ``summary.skipped``
  and never reach the model.
* **The write.** A valid result lands atomically as ``seg-NNN/summary.json``,
  then ``summary.completed``; an invalid or failed call records
  ``summary.failed`` and writes nothing; a repeat over the same input is a no-op.
* **The real command line.** ``run_claude`` isolates the child: fresh session
  id, no settings, no tools, clauDNA's child marker, the transcript on stdin.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from conftest import ACTOR, ORIGIN, PLANTED

from claudna.session_store import schema, summarize, transcript
from claudna.session_store.fsio import exclusive_lock
from claudna.session_store.project import STALE_PENDING_S, summary_verdict

OPTED_IN = {"enabled": True, "vault": None}  # an interactive session that opted into harvest: a summary has a reader

GOOD_OUTPUT = {
    "journey": {"title": "Fix the flaky auth test", "intent": "Make CI green", "outcome": "shipped",
                "arc": [{"step": "pinned the clock", "result": "tests pass"}],
                "done": [{"text": "pinned the clock in the auth test"}], "in_progress": [], "next": []},
    "blocks": [{"home": "entity", "subject_hint": {"name": "auth service", "kind": "service", "aliases": []},
                "claim": "The auth test is flaky unless the clock is pinned.", "asserted_by": "agent",
                "tags": ["tech:python"]}],
    "procedures": [],
}


def record(kind: str, content, **extra) -> dict:
    return {"type": kind, "message": {"role": kind, "content": content}, **extra}


def write_transcript(path: Path, records: list[dict]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


DIALOGUE = [
    record("user", "<system-reminder>injected context</system-reminder>fix the flaky auth test"),
    record("assistant", [{"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": "Looking at it."},
                         {"type": "tool_use", "name": "Bash", "input": {"command": "pytest"}}]),
    record("user", [{"type": "tool_result", "content": "SECRET=abc 1 failed"}]),
    record("assistant", "subagent chatter", isSidechain=True),
    {"type": "attachment", "attachment": {"type": "environment"}},
    record("assistant", [{"type": "text", "text": "Fixed it by pinning the clock."}]),
]


class FakeRunner:
    def __init__(self, output=None, error=None):
        self.output, self.error, self.calls = output or GOOD_OUTPUT, error, []

    def __call__(self, system_prompt, dialogue, output_schema, model, env):
        self.calls.append({"system": system_prompt, "dialogue": dialogue, "schema": output_schema, "model": model})
        if self.error:
            raise self.error
        return self.output, 0.003


@pytest.fixture
def sealed(store, tmp_path):
    """A session whose first segment covers DIALOGUE and is sealed."""
    path = tmp_path / "t.jsonl"
    write_transcript(path, DIALOGUE)
    h = store.session("sess-1")
    h.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=str(path), harvest=OPTED_IN)
    h.open_segment("session_open", 0)
    h.seal_segment(path.stat().st_size, "precompact")
    return h


def events(handle) -> list[str]:
    return [json.loads(line)["kind"] for line in handle.paths.lifecycle.read_text().splitlines()]


def summary_status(handle) -> str:
    return json.loads(handle.paths.segment(1).segment_json.read_text())["summary"]["status"]


# ── the transcript reader ────────────────────────────────────────────────────


class TestTranscript:
    def test_only_user_and_assistant_prose_is_kept(self, tmp_path):
        path = tmp_path / "t.jsonl"
        write_transcript(path, DIALOGUE)
        turns = transcript.read_range(path, 0, None)
        assert [(t.role, t.text) for t in turns] == [
            ("user", "fix the flaky auth test"),
            ("assistant", "Looking at it."),
            ("assistant", "Fixed it by pinning the clock."),
        ]

    def test_lines_the_range_cuts_are_skipped(self, tmp_path):
        path = tmp_path / "t.jsonl"
        write_transcript(path, [record("user", "one"), record("user", "two"), record("user", "three")])
        data = path.read_bytes()
        first_end = data.index(b"\n") + 1
        mid_second = first_end + 10
        turns = transcript.read_range(path, mid_second, len(data) - 5)
        assert [t.text for t in turns] == []  # "two" starts before the range, "three" ends after it
        assert [t.text for t in transcript.read_range(path, first_end - 1, len(data))] == ["two", "three"]

    def test_a_range_that_starts_on_a_line_boundary_keeps_its_first_line(self, tmp_path):
        path = tmp_path / "t.jsonl"
        write_transcript(path, [record("user", "one"), record("user", "two")])
        boundary = path.read_bytes().index(b"\n") + 1
        assert [t.text for t in transcript.read_range(path, boundary, None)] == ["two"]

    def test_render_keeps_the_most_recent_text(self):
        turns = [transcript.Turn("user", "a" * 50), transcript.Turn("assistant", "b" * 50)]
        out = transcript.render(turns, limit=60)
        assert out.startswith("[…earlier turns cut…]") and out.endswith("b" * 50)

    def test_unknown_records_are_skipped_not_fatal(self, tmp_path):
        path = tmp_path / "t.jsonl"
        path.write_text('{"type":"user","message":"not a dict"}\nnot json\n' + json.dumps(record("user", "ok")) + "\n")
        assert [t.text for t in transcript.read_range(path, 0, None)] == ["ok"]


# ── the summarizer ───────────────────────────────────────────────────────────


class TestSummarySchema:
    def test_the_artifacts_summary_fields_are_exactly_the_model_output(self):
        full = schema.load("segment-summary")
        model = full["$defs"]["model_output"]
        assert {k: full["properties"][k] for k in model["properties"]} == model["properties"]
        assert set(model["required"]) <= set(full["required"])
        assert "$ref" not in json.dumps(model)  # it goes to claude --json-schema as is


class TestSummarize:
    def test_a_sealed_segment_is_summarized_validated_and_recorded(self, sealed):
        runner = FakeRunner()
        assert summarize.summarize(sealed, 1, env={}, runner=runner) == "summarized: 1 block(s)"
        (call,) = runner.calls
        assert "untrusted" in call["system"] and call["model"] == "haiku"
        assert "SECRET" not in call["dialogue"] and "injected" not in call["dialogue"]
        assert call["schema"] == schema.load("segment-summary")["$defs"]["model_output"]
        artifact = json.loads((sealed.paths.segment(1).dir / "summary.json").read_text())
        assert schema.validate(artifact, schema.load("segment-summary")) == []
        assert {k: artifact[k] for k in GOOD_OUTPUT} == GOOD_OUTPUT and artifact["input"]["turns"] == 3
        assert events(sealed)[-2:] == ["summary.requested", "summary.completed"]
        assert summary_status(sealed) == "done"

    def test_a_repeat_over_the_same_input_is_a_no_op(self, sealed):
        summarize.summarize(sealed, 1, env={}, runner=FakeRunner())
        runner = FakeRunner()
        assert summarize.summarize(sealed, 1, env={}, runner=runner) == "ignored: already summarized"
        assert runner.calls == []

    def test_an_invalid_summary_over_the_same_input_is_rebuilt_not_ignored(self, sealed):
        """Else harvest's retry of an unreadable summary is a no-op forever: no new request, so no attempt cap."""
        summarize.summarize(sealed, 1, env={}, runner=FakeRunner())
        path = sealed.paths.segment(1).dir / "summary.json"
        doc = json.loads(path.read_text())
        path.write_text(json.dumps({**doc, "blocks": [{"home": "galaxy", "claim": "x"}]}))  # provenance intact
        runner = FakeRunner()
        assert summarize.summarize(sealed, 1, env={}, runner=runner).startswith("summarized")
        assert len(runner.calls) == 1

    def test_an_invalid_result_is_a_failure_and_writes_nothing(self, sealed):
        bad = {**GOOD_OUTPUT, "blocks": [{"home": "galaxy", "claim": "x"}]}
        out = summarize.summarize(sealed, 1, env={}, runner=FakeRunner(output=bad))
        assert out.startswith("failed: invalid summary")
        assert not (sealed.paths.segment(1).dir / "summary.json").exists()
        assert events(sealed)[-1] == "summary.failed" and summary_status(sealed) == "failed"

    def test_a_failed_call_is_recorded(self, sealed):
        err = summarize.SummarizerError("claude timed out after 180s", retryable=True)
        assert summarize.summarize(sealed, 1, env={}, runner=FakeRunner(error=err)).startswith("failed")
        last = json.loads(sealed.paths.lifecycle.read_text().splitlines()[-1])
        assert last["data"] == {"job_id": last["data"]["job_id"], "error": "claude timed out after 180s",
                                "retryable": True}

    @pytest.mark.parametrize("setup,env,reason", [
        (lambda h: h.set_private(True), {}, "private"),
        (lambda h: h.set_private(True), {"CLAUDNA_SESSION_SUMMARY": "1"}, "private"),  # private wins over the switch
        (lambda h: None, {"CLAUDNA_SESSION_SUMMARY": "0"}, "disabled"),
    ])
    def test_gates_skip_without_calling_the_model(self, sealed, setup, env, reason):
        setup(sealed)
        runner = FakeRunner()
        assert summarize.summarize(sealed, 1, env=env, runner=runner) == f"skipped: {reason}"
        assert runner.calls == [] and summary_status(sealed) == "skipped"

    @pytest.mark.parametrize("kind", ["headless", "bot"])
    def test_headless_and_bot_sessions_are_off_unless_switched_on(self, store, tmp_path, kind):
        path = tmp_path / "t.jsonl"
        write_transcript(path, DIALOGUE)
        h = store.session("sess-h")
        h.open_session("startup", actor={**ACTOR, "kind": kind}, origin=ORIGIN, transcript_path=str(path),
                       harvest=OPTED_IN)
        h.open_segment("session_open", 0)
        h.seal_segment(path.stat().st_size, "session_end")
        assert summarize.summarize(h, 1, env={}, runner=FakeRunner()) == "skipped: headless"
        assert summarize.summarize(h, 1, env={"CLAUDNA_SESSION_SUMMARY": "1"}, runner=FakeRunner()) \
            == "summarized: 1 block(s)"

    @pytest.mark.parametrize("kind", ["interactive", "headless", "bot"])
    def test_recorded_default_runs_and_recorded_opt_out_blocks_other_workers(self, store, tmp_path, kind):
        path = tmp_path / "t.jsonl"
        write_transcript(path, DIALOGUE)
        for enabled in (False, True):
            h = store.session(f"new-{kind}-{enabled}")
            h.open_session("startup", actor={**ACTOR, "kind": kind}, origin=ORIGIN,
                           transcript_path=str(path), harvest=OPTED_IN, summary_enabled=enabled)
            h.open_segment("session_open", 0)
            h.seal_segment(path.stat().st_size, "session_end")
            runner = FakeRunner()
            env = {} if enabled else {"CLAUDNA_SESSION_SUMMARY": "1"}
            result = summarize.summarize(h, 1, env=env, runner=runner)
            assert result == ("summarized: 1 block(s)" if enabled else "skipped: disabled")
            assert bool(runner.calls) is enabled
            assert h.paths.segment(1).summary.exists() is enabled

    def test_a_missing_transcript_and_a_slice_without_user_turns_are_skipped(self, sealed, tmp_path):
        (tmp_path / "t.jsonl").unlink()
        assert summarize.summarize(sealed, 1, env={}, runner=FakeRunner()) == "skipped: no_transcript"
        write_transcript(tmp_path / "t.jsonl", [record("assistant", "only me")] * 20)
        assert summarize.summarize(sealed, 1, env={}, runner=FakeRunner()) == "skipped: trivial"

    def test_a_transcript_under_a_non_directory_is_skipped(self, store, tmp_path):
        parent = tmp_path / "not-a-directory"
        parent.write_text("file, not a directory")
        path = parent / "transcript.jsonl"
        handle = store.session("sess-not-a-directory")
        handle.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=str(path),
                            harvest=OPTED_IN)
        handle.open_segment("session_open", 0)
        handle.seal_segment(0, "precompact")

        assert summarize.summarize(handle, 1, env={}, runner=FakeRunner()) == "skipped: no_transcript"
        assert events(handle)[-1] == "summary.skipped"

    @pytest.mark.parametrize("error_type", [OSError, PermissionError])
    def test_a_transcript_read_oserror_is_retryable(self, sealed, monkeypatch, error_type):
        original_read = summarize.read_range

        def fail_read(*args, **kwargs):
            raise error_type("transient transcript read failure")

        monkeypatch.setattr(summarize, "read_range", fail_read)
        runner = FakeRunner()
        result = summarize.summarize(sealed, 1, env={}, runner=runner)
        last = json.loads(sealed.paths.lifecycle.read_text().splitlines()[-1])

        assert result.startswith(f"failed: {error_type.__name__}: transient transcript read failure")
        assert (last["kind"], last["data"]["retryable"]) == ("summary.failed", True)
        lifecycle = [json.loads(line) for line in sealed.paths.lifecycle.read_text().splitlines()]
        assert summary_verdict(lifecycle, time.time() + STALE_PENDING_S + 1) == "retry"
        assert runner.calls == []

        monkeypatch.setattr(summarize, "read_range", original_read)
        assert summarize.summarize(sealed, 1, env={}, runner=runner) == "summarized: 1 block(s)"
        assert len(runner.calls) == 1
        assert events(sealed)[-1] == "summary.completed"

    def test_an_unsealed_segment_or_a_missing_one_is_left_alone(self, store, tmp_path):
        h = store.session("sess-u")
        h.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=None)
        h.open_segment("session_open", 0)
        assert summarize.summarize(h, 1, env={}, runner=FakeRunner()).startswith("ignored: segment 1 is not")
        assert summarize.summarize(h, 9, env={}, runner=FakeRunner()) == "ignored: no segment 9"

    def test_one_summarizer_per_segment(self, sealed):
        with exclusive_lock(sealed.paths.segment(1).summarize_lock, blocking=False) as taken:
            assert taken
            out = summarize.summarize(sealed, 1, env={}, runner=FakeRunner())
        assert out == "ignored: another summarizer holds the segment"

    def test_a_re_seal_during_a_run_is_summarized_by_the_same_worker(self, sealed, tmp_path):
        path = tmp_path / "t.jsonl"

        class ResealingRunner(FakeRunner):
            def __call__(self, *args):
                if not self.calls:  # a later /compact re-seals while this call runs
                    with path.open("a") as fh:
                        fh.write(json.dumps(record("user", "and one more thing")) + "\n")
                    sealed.seal_segment(path.stat().st_size, "precompact")
                return super().__call__(*args)

        runner = ResealingRunner()
        assert summarize.summarize(sealed, 1, env={}, runner=runner).startswith("summarized")
        assert len(runner.calls) == 2 and "one more thing" in runner.calls[1]["dialogue"]
        artifact = json.loads((sealed.paths.segment(1).dir / "summary.json").read_text())
        assert artifact["input"]["range"]["end"] == path.stat().st_size


# ── the real command line, against a fake claude ─────────────────────────────


FAKE_CLAUDE = """#!/usr/bin/env python3
import json, os, sys
dialogue = sys.stdin.read()
with open(os.environ["FAKE_LOG"], "w") as fh:
    json.dump({"argv": sys.argv[1:], "stdin": dialogue, "child": os.environ.get("CLAUDNA_SESSION_CHILD"),
               "inherited": os.environ.get("CLAUDE_CODE_SESSION_ID")}, fh)
print(json.dumps({"is_error": False, "structured_output": json.loads(os.environ["FAKE_OUTPUT"]),
                  "total_cost_usd": 0.001}))
"""


class TestRunClaude:
    @pytest.mark.parametrize("inherited,expected", [
        (None, "claudna.role=summarizer"),
        ("claudlobby.agent_cli=claude", "claudlobby.agent_cli=claude,claudna.role=summarizer"),
        ("claudna.role=summarizer", "claudna.role=summarizer"),
        ("claudna.role=worker", "claudna.role=summarizer"),
        ("claudna.role=summarizer,claudna.role=worker", "claudna.role=summarizer"),
        ("service.name=worker, claudna.role = summarizer ", "service.name=worker,claudna.role=summarizer"),
    ])
    def test_the_child_tags_its_telemetry(self, monkeypatch, inherited, expected):
        captured = {}

        def run(*args, **kwargs):
            captured.update(kwargs["env"])
            return subprocess.CompletedProcess(args[0], 0, '{"structured_output": {}}', "")

        monkeypatch.setattr(subprocess, "run", run)
        env = {"PATH": "/fake-bin", "CLAUDE_CODE_SESSION_ID": "parent"}
        if inherited is not None:
            env["OTEL_RESOURCE_ATTRIBUTES"] = inherited
        summarize.run_claude("s", "d", {}, "haiku", env)
        assert captured == {"PATH": "/fake-bin", "CLAUDNA_SESSION_CHILD": "1", "OTEL_RESOURCE_ATTRIBUTES": expected}
        assert env["CLAUDE_CODE_SESSION_ID"] == "parent"

    def test_the_child_is_isolated_and_reads_the_transcript_from_stdin(self, tmp_path):
        fake = tmp_path / "claude"
        fake.write_text(FAKE_CLAUDE)
        fake.chmod(0o755)
        log = tmp_path / "log.json"
        env = {"PATH": os.environ["PATH"], "CLAUDNA_CLAUDE_BIN": str(fake), "FAKE_LOG": str(log),
               "FAKE_OUTPUT": json.dumps(GOOD_OUTPUT), "CLAUDE_CODE_SESSION_ID": "parent-sid"}
        output, cost = summarize.run_claude("SYSTEM", "the dialogue", {"type": "object"}, "haiku", env)
        seen = json.loads(log.read_text())
        argv = seen["argv"]
        assert (output, cost) == (GOOD_OUTPUT, 0.001)
        assert seen["stdin"] == "the dialogue" and seen["child"] == "1" and seen["inherited"] is None
        assert argv[argv.index("--setting-sources") + 1] == "" and argv[argv.index("--tools") + 1] == ""
        assert argv[argv.index("--system-prompt") + 1] == "SYSTEM"
        assert "--strict-mcp-config" in argv and "--no-session-persistence" in argv
        assert argv[argv.index("--session-id") + 1] != "parent-sid"

    def test_a_missing_binary_is_a_permanent_failure(self, tmp_path):
        with pytest.raises(summarize.SummarizerError) as exc:
            summarize.run_claude("s", "d", {}, "haiku", {"CLAUDNA_CLAUDE_BIN": str(tmp_path / "nope")})
        assert exc.value.retryable is False

    def test_output_that_is_not_json_is_a_retryable_failure(self, tmp_path):
        fake = tmp_path / "claude"
        fake.write_text("#!/bin/sh\necho 'rate limited' >&2\nexit 1\n")
        fake.chmod(0o755)
        with pytest.raises(summarize.SummarizerError) as exc:
            summarize.run_claude("s", "d", {}, "haiku", {"CLAUDNA_CLAUDE_BIN": str(fake), "PATH": os.environ["PATH"]})
        assert exc.value.retryable and "rate limited" in str(exc.value)


class TestRedaction:
    def test_credentials_in_the_dialogue_never_reach_the_model(self, store, tmp_path):
        path = tmp_path / "t.jsonl"
        write_transcript(path, [record("user", "deploy with GITHUB_TOKEN=" + "ghp" + "_" + "aB3" * 12),
                                record("assistant", [{"type": "text", "text": "done"}])])
        h = store.session("sess-r")
        h.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=str(path), harvest=OPTED_IN)
        h.open_segment("session_open", 0)
        h.seal_segment(path.stat().st_size, "precompact")
        runner = FakeRunner()
        summarize.summarize(h, 1, env={}, runner=runner)
        assert "aB3aB3" not in runner.calls[0]["dialogue"] and "[REDACTED]" in runner.calls[0]["dialogue"]


FAKE_ANTHROPIC_KEY = "sk-" + "ant-" + "api03-" + "aB3_cD4-eF5" * 4  # assembled: never a contiguous literal


def sealed_over(store, tmp_path, records, sid="sess-b1"):
    path = tmp_path / f"{sid}.jsonl"
    write_transcript(path, records)
    h = store.session(sid)
    h.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=str(path), harvest=OPTED_IN)
    h.open_segment("session_open", 0)
    h.seal_segment(path.stat().st_size, "precompact")
    return h


class TestNothingSecretLeavesTheSummarizer:
    """B1 (#373 review): the model's output is redacted too, and shell I/O never reaches it."""

    def test_a_key_the_model_echoes_is_redacted_in_summary_json(self, store, tmp_path):
        h = sealed_over(store, tmp_path, DIALOGUE)
        leaky = {**GOOD_OUTPUT, "blocks": [{**GOOD_OUTPUT["blocks"][0], "claim": f"The key is {FAKE_ANTHROPIC_KEY}."}],
                 "journey": {**GOOD_OUTPUT["journey"], "title": f"Rotate {FAKE_ANTHROPIC_KEY}"}}
        assert summarize.summarize(h, 1, env={}, runner=FakeRunner(output=leaky)).startswith("summarized")
        written = (h.paths.segment(1).dir / "summary.json").read_text()
        assert "aB3_cD4" not in written and written.count("[REDACTED]") == 2

    def test_shell_io_recorded_as_user_text_never_reaches_the_model(self, store, tmp_path):
        bang = "<bash-input>cat .env</bash-input><bash-stdout>DB_PASSWORD=hunter2hunter2</bash-stdout>"
        h = sealed_over(store, tmp_path, [record("user", bang), record("user", "now fix the login bug"),
                                          record("assistant", [{"type": "text", "text": "fixed"}])])
        runner = FakeRunner()
        summarize.summarize(h, 1, env={}, runner=runner)
        dialogue = runner.calls[0]["dialogue"]
        assert "hunter2" not in dialogue and "cat .env" not in dialogue and "fix the login bug" in dialogue

    def test_the_model_cannot_overwrite_provenance(self, store, tmp_path):
        h = sealed_over(store, tmp_path, DIALOGUE)
        spoof = {**GOOD_OUTPUT, "sid": "SPOOFED", "producer": {"model": "gpt-9"}}
        out = summarize.summarize(h, 1, env={}, runner=FakeRunner(output=spoof))
        assert out.startswith("failed: invalid summary")  # extra keys are not model output
        assert not (h.paths.segment(1).dir / "summary.json").exists()

    def test_a_worker_error_is_recorded_as_a_failure(self, store, tmp_path):
        h = sealed_over(store, tmp_path, DIALOGUE)
        out = summarize.summarize(h, 1, env={}, runner=FakeRunner(error=RuntimeError("boom")))
        last = json.loads(h.paths.lifecycle.read_text().splitlines()[-1])
        assert out.startswith("failed: RuntimeError") and (last["kind"], last["data"]["retryable"]) == \
            ("summary.failed", True)

    def test_a_lone_surrogate_in_the_transcript_is_not_fatal(self, store, tmp_path):
        path = tmp_path / "s.jsonl"
        path.write_text(json.dumps(record("user", "bad \ud800 char")) + "\n", encoding="utf-8", errors="surrogatepass")
        h = store.session("sess-s")
        h.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=str(path), harvest=OPTED_IN)
        h.open_segment("session_open", 0)
        h.seal_segment(path.stat().st_size, "precompact")
        assert summarize.summarize(h, 1, env={}, runner=FakeRunner()).startswith("summarized")


class TestRegressionsThatBite:
    """#373 review: each of these fails when its fix is reverted (mutation-checked)."""

    def fake(self, tmp_path, script: str) -> dict:
        fake = tmp_path / "claude"
        fake.write_text(script)
        fake.chmod(0o755)
        return {"PATH": os.environ["PATH"], "CLAUDNA_CLAUDE_BIN": str(fake), "FAKE_LOG": str(tmp_path / "log.json"),
                "FAKE_OUTPUT": json.dumps(GOOD_OUTPUT)}

    def test_redaction_runs_before_the_input_cut(self, store, tmp_path, monkeypatch):
        token = "ghp" + "_" + "aB3" * 12
        h = sealed_over(store, tmp_path, [record("user", f"use {token} to deploy"),
                                          record("assistant", [{"type": "text", "text": "ok"}])])
        # Cut so that, unredacted, only the tail of the token survives: a tail no pattern knows.
        monkeypatch.setattr(summarize, "INPUT_LIMIT", len(f"{token[10:]} to deploy\n\n[assistant]\nok"))
        runner = FakeRunner()
        summarize.summarize(h, 1, env={}, runner=runner)
        assert "aB3aB3" not in runner.calls[0]["dialogue"]

    def test_the_output_format_and_schema_flags_are_passed(self, tmp_path):
        env = self.fake(tmp_path, FAKE_CLAUDE)
        wanted = {"type": "object", "properties": {"x": {"type": "string"}}}
        summarize.run_claude("s", "d", wanted, "haiku", env)
        argv = json.loads((tmp_path / "log.json").read_text())["argv"]
        assert argv[argv.index("--output-format") + 1] == "json"
        assert json.loads(argv[argv.index("--json-schema") + 1]) == wanted
        assert argv[argv.index("--model") + 1] == "haiku"

    @pytest.mark.parametrize("reply", ['[1, 2]', '{"is_error": false, "structured_output": [1]}',
                                       '{"is_error": false, "structured_output": "text"}'])
    def test_a_reply_that_is_not_an_object_is_a_retryable_failure(self, tmp_path, reply):
        env = self.fake(tmp_path, f"#!/bin/sh\ncat > /dev/null\necho '{reply}'\n")
        with pytest.raises(summarize.SummarizerError) as exc:
            summarize.run_claude("s", "d", {}, "haiku", env)
        assert exc.value.retryable and "no structured output" in str(exc.value)

    @pytest.mark.parametrize("oversize", [
        {"journey": {**GOOD_OUTPUT["journey"], "title": "x" * 121}},
        {"blocks": [GOOD_OUTPUT["blocks"][0]] * 21},
    ])
    def test_the_length_and_count_caps_are_enforced(self, store, tmp_path, oversize):
        h = sealed_over(store, tmp_path, DIALOGUE)
        out = summarize.summarize(h, 1, env={}, runner=FakeRunner(output={**GOOD_OUTPUT, **oversize}))
        assert out.startswith("failed: invalid summary")
        assert not (h.paths.segment(1).dir / "summary.json").exists()



def test_a_worker_crash_is_logged_under_its_own_request(store, tmp_path):
    """#387 review: a crash after summary.requested ends that request, not a second phantom attempt."""
    from claudna.session_store import project, summarize

    path = tmp_path / "t.jsonl"
    write_transcript(path, DIALOGUE)
    h = store.session("s1")
    h.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=str(path), harvest=OPTED_IN)
    h.open_segment("session_open", 0)
    h.seal_segment(path.stat().st_size, "precompact")

    def crash(*a, **k):
        raise KeyError("boom")  # not a SummarizerError

    summarize.summarize(h, 1, env={}, runner=crash)
    events = [e for e in project.load_lifecycle(h.paths).events if e["kind"].startswith("summary.")]
    assert [e["kind"] for e in events] == ["summary.requested", "summary.failed"]
    assert events[0]["data"]["job_id"] == events[1]["data"]["job_id"]




class TestInstructionScreen:
    def test_a_planted_block_is_dropped_before_the_summary_is_written_and_logged_without_its_text(self, sealed):
        output = {**GOOD_OUTPUT, "blocks": [*GOOD_OUTPUT["blocks"], PLANTED]}
        assert summarize.summarize(sealed, 1, env={}, runner=FakeRunner(output)) == "summarized: 1 block(s)"
        written = json.loads(sealed.paths.segment(1).summary.read_text())
        assert written["blocks"] == GOOD_OUTPUT["blocks"]
        assert schema.validate(written, schema.load("segment-summary")) == []
        log = sealed.paths.lifecycle.read_text()
        event = next(json.loads(line) for line in log.splitlines() if '"summary.screened"' in line)
        assert event["data"]["blocks_dropped"] == 1 and event["data"]["strings_withheld"] == 0
        assert "pipe-to-shell" in event["data"]["patterns"] and "curl" not in log

    def test_a_clean_summary_logs_no_screen_event(self, sealed):
        summarize.summarize(sealed, 1, env={}, runner=FakeRunner())
        assert '"summary.screened"' not in sealed.paths.lifecycle.read_text()

    def test_the_prompt_file_carries_the_version_summaries_record(self):
        assert f"prompt_version: {summarize.PROMPT_VERSION} " in summarize.PROMPT_FILE.read_text()

    def test_fingerprints_are_cut_only_between_whole_hashes(self):
        joined = summarize._whole(f"{n:012x}" for n in range(90))
        kept, rest = joined.rsplit(",", 1)
        assert len(joined) <= 400 and rest.startswith("+") and int(rest[1:]) + len(kept.split(",")) == 90
        assert all(len(fp) == 12 for fp in kept.split(","))



@pytest.fixture
def codex_segment(store):
    path = Path(__file__).resolve().parent / "fixtures/codex/codex-rollout-golden.jsonl"
    h = store.session("codex-summary")
    h.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=str(path),
                   harvest=OPTED_IN, agent_cli="codex")
    h.open_segment("session_open", 0)
    h.seal_segment(path.stat().st_size, "session_end")
    return h


def test_detached_summary_selects_reader_from_recorded_agent_cli(codex_segment):
    h = codex_segment
    runner = FakeRunner()
    assert summarize.summarize(h, 1, env={}, runner=runner) == "summarized: 1 block(s)"
    assert runner.calls[0]["dialogue"] == "[user]\n<redacted-text>\n\n[assistant]\n<redacted-text>"
    assert runner.calls[0]["model"] == "haiku"  # Explicit runner injection retains the Claude default.


def test_codex_never_selects_claude_implicitly(codex_segment, monkeypatch):
    from claudna.session_store import harvest

    def forbidden(*args, **kwargs):
        pytest.fail("disabled worker touched the transcript or launched a provider")

    monkeypatch.setattr(summarize, "read_range", forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)
    env = {"CLAUDNA_SESSION_SUMMARY": "1", "CLAUDNA_SUMMARY_MODEL": "haiku", "CLAUDNA_CLAUDE_BIN": "claude"}
    assert summarize.summarize(codex_segment, 1, env=env) == "skipped: disabled"
    assert harvest._resummarize(codex_segment, 1, env) == "skipped: disabled"
    assert "summary.requested" not in events(codex_segment)
    assert not codex_segment.paths.segment(1).summary.exists()


def test_codex_preserves_completed_summary(codex_segment):
    assert summarize.summarize(codex_segment, 1, env={}, runner=FakeRunner()).startswith("summarized")
    assert summarize.summarize(codex_segment, 1, env={}) == "ignored: already summarized"
    assert summary_status(codex_segment) == "done"


@pytest.mark.parametrize("extra_bytes", [0, 1])
def test_codex_close_preserves_only_current_completed_summary(codex_segment, store, extra_bytes):
    from claudna.session_store import boundaries, export
    from claudna.session_store.project import load_lifecycle, session_facts

    end = codex_segment.boundary(1).last_seal["data"]["end"]
    codex_segment.seal_segment(end, "precompact")
    summarize.summarize(codex_segment, 1, env={}, runner=FakeRunner())
    codex_segment.end_session(end + extra_bytes, "other")
    facts = session_facts(load_lifecycle(codex_segment.paths).events)
    boundaries._summarize_segment(codex_segment, 1, facts, {}, lambda *args: pytest.fail("spawn"))
    assert summary_status(codex_segment) == ("skipped" if extra_bytes else "done")
    assert len(export.export(store, "reader")["items"]) == (0 if extra_bytes else 1)


def response():
    blocks = [{**GOOD_OUTPUT["blocks"][0], "section_hint": None},
              {**PLANTED, "section_hint": None, "tags": None}]
    part = {"type": "output_text", "text": json.dumps({**GOOD_OUTPUT, "blocks": blocks})}
    message = {"type": "message", "role": "assistant", "status": "completed", "content": [part]}
    return {"model": "fixture", "status": "completed", "output": [message],
            "usage": {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150}}


def test_codex_single_request_and_export(store, codex_segment):
    from claudna.session_store import export

    codex_segment.close_session("other")
    requests = []
    runner = summarize.CodexRunner("fixture", lambda req: requests.append(req) or response())
    env = {"CLAUDNA_SUMMARY_MODEL": "haiku", "PRIVATE_MARKER": "never-forward"}
    assert summarize.summarize(codex_segment, 1, env=env, runner=runner) == "summarized: 1 block(s)"
    assert summarize.summarize(store.session(codex_segment.sid), 1, env={}, runner=runner).startswith("ignored:")
    request, = requests
    assert request["input"] == "[user]\n<redacted-text>\n\n[assistant]\n<redacted-text>"
    assert request["model"] == "fixture" and "never-forward" not in json.dumps(request)
    assert request["tools"] == [] and request["tool_choice"] == "none" and not request["parallel_tool_calls"]
    assert not request["store"] and not request["stream"] and request["max_output_tokens"] == 4096
    assert request["text"]["format"]["strict"] is True
    assert "untrusted" in request["instructions"]
    assert "Claude Code" not in request["instructions"]
    assert schema.validate(GOOD_OUTPUT, schema.load("segment-summary")["$defs"]["model_output"]) == []
    artifact = json.loads(codex_segment.paths.segment(1).summary.read_text())
    assert schema.validate(artifact, schema.load("segment-summary")) == []
    assert artifact["producer"]["model"] == "fixture" and artifact["producer"]["cost_usd"] is None
    assert artifact["producer"]["prompt_version"] in request["instructions"]
    assert artifact["blocks"] == GOOD_OUTPUT["blocks"]
    assert events(codex_segment)[-3:] == ["summary.requested", "summary.screened", "summary.completed"]
    first = export.export(store, "reader")
    assert first == export.export(store, "reader")
    assert first["schema"] == "claudna.export/1"
    assert [item["summary"] for item in first["items"]] == [artifact]
    with pytest.raises(ValueError):
        export.ack(store, "reader", codex_segment.sid, 2)
    for _ in range(2):
        assert export.ack(store, "reader", codex_segment.sid, 1) == 1
    assert not export.export(store, "reader")["items"]


@pytest.mark.parametrize("case", ["tool", "mixed", "refusal", "missing", "excess", "mismatch", "error",
                                  "malformed", "invalid", "incomplete", "model"])
def test_codex_rejects_without_continuation_or_error_echo(codex_segment, case):
    calls = []

    def respond(request):
        calls.append(request)
        reply = response()
        tool = {"type": "function_call", "name": "request_user_input", "arguments": "private-marker"}
        if case == "tool":
            reply["output"] = [tool]
        elif case == "mixed":
            reply["output"].append(tool)
        elif case == "refusal":
            reply["output"][0]["content"] = [{"type": "refusal", "refusal": "private-marker"}]
        elif case == "missing":
            del reply["usage"]
        elif case == "excess":
            reply["usage"].update(output_tokens=4097, total_tokens=4197)
        elif case == "mismatch":
            reply["usage"]["total_tokens"] = 0
        elif case == "error":
            raise OSError("private-marker")
        elif case == "malformed":
            return None
        elif case == "invalid":
            reply["output"][0]["content"][0]["text"] = '{"private-marker":true}'
        elif case == "incomplete":
            reply["status"] = "incomplete"
        elif case == "model":
            reply["model"] = "unknown"
        return reply

    runner = summarize.CodexRunner("fixture", respond)
    assert summarize.summarize(codex_segment, 1, env={}, runner=runner).startswith("failed:")
    assert summarize.summarize(codex_segment, 1, env={}, runner=runner).startswith("ignored:")
    assert len(calls) == 1
    assert events(codex_segment)[-2:] == ["summary.requested", "summary.failed"]
    assert "private-marker" not in codex_segment.paths.lifecycle.read_text()
    assert not codex_segment.paths.segment(1).summary.exists()


def test_codex_retry_budget(codex_segment):
    from claudna.session_store.summary_provider import RequestNotSent

    calls = []

    def preflight(request):
        calls.append(request)
        raise RequestNotSent

    runner = summarize.CodexRunner("fixture", preflight)
    for _ in range(4):
        summarize.summarize(codex_segment, 1, env={}, runner=runner)
    assert len(calls) == events(codex_segment).count("summary.requested") == 3


def test_codex_refusal_remains_terminal_after_disabled_worker(codex_segment):
    calls = []
    runner = summarize.CodexRunner("fixture", lambda req: calls.append(req) or {"status": "incomplete"})
    assert summarize.summarize(codex_segment, 1, env={}, runner=runner).startswith("failed:")
    summarize.summarize(codex_segment, 1, env={})
    summarize.summarize(codex_segment, 1, env={"CLAUDNA_SESSION_SUMMARY": "0"}, runner=runner)
    assert summarize.summarize(codex_segment, 1, env={}, runner=runner).startswith("ignored:")
    assert len(calls) == 1


def test_codex_private_skip_survives_privacy_change(codex_segment, store):
    from claudna.session_store import export

    codex_segment.close_session("other")
    codex_segment.set_private(True)
    assert summarize.summarize(codex_segment, 1, env={}) == "skipped: private"
    codex_segment.set_private(False)
    before = events(codex_segment)
    runner = summarize.CodexRunner("fixture", lambda req: pytest.fail("sent private segment"))
    for selected in (None, runner):
        summarize.summarize(codex_segment, 1, env={}, runner=selected)
        assert not export.export(store, "reader", include_skipped=True)["items"]
    assert events(codex_segment) == before


@pytest.mark.parametrize("unsent", [False, True])
def test_unchanged_close_does_not_reset_codex_attempts(codex_segment, unsent):
    from claudna.session_store.summary_provider import RequestNotSent

    calls = []

    def respond(request):
        calls.append(request)
        if unsent:
            raise RequestNotSent()
        return {"status": "incomplete"}

    runner = summarize.CodexRunner("fixture", respond)
    for _ in range(3 if unsent else 1):
        assert summarize.summarize(codex_segment, 1, env={}, runner=runner).startswith("failed")
    codex_segment.end_session(codex_segment.boundary(1).last_seal["data"]["end"], "other")
    assert summarize.summarize(codex_segment, 1, env={}, runner=runner).startswith("ignored")
    assert len(calls) == (3 if unsent else 1)


@pytest.mark.parametrize("success", [False, True])
def test_private_close_during_codex_request_wins(codex_segment, store, success):
    from claudna.session_store import boundaries, export
    from claudna.session_store.project import load_lifecycle, session_facts

    def respond(request):
        codex_segment.set_private(True)
        codex_segment.end_session(codex_segment.boundary(1).last_seal["data"]["end"], "other")
        facts = session_facts(load_lifecycle(codex_segment.paths).events)
        boundaries._summarize_segment(codex_segment, 1, facts, {}, lambda *args: pytest.fail("spawn"))
        return response() if success else {}

    runner = summarize.CodexRunner("fixture", respond)
    summarize.summarize(codex_segment, 1, env={}, runner=runner)
    codex_segment.set_private(False)
    assert not export.export(store, "reader", include_skipped=True)["items"]
    assert events(codex_segment)[-2] == "summary.skipped"
    assert not codex_segment.paths.segment(1).summary.exists()


def test_codex_worker_finishing_before_disabled_skip_keeps_export(codex_segment, store, monkeypatch):
    from claudna.session_store import boundaries, export
    from claudna.session_store.project import load_lifecycle, session_facts

    codex_segment.close_session("other")
    facts = session_facts(load_lifecycle(codex_segment.paths).events)
    record = codex_segment.record_summary

    def interleave(index, kind, data):
        monkeypatch.setattr(codex_segment, "record_summary", record)
        summarize.summarize(codex_segment, index, env={}, runner=FakeRunner())
        return record(index, kind, data)

    monkeypatch.setattr(codex_segment, "record_summary", interleave)
    boundaries._summarize_segment(codex_segment, 1, facts, {}, lambda *args: pytest.fail("spawn"))
    assert len(export.export(store, "reader")["items"]) == 1


def test_disabled_replay_keeps_completed_codex_export(codex_segment, store):
    from claudna.session_store import export

    codex_segment.close_session("other")
    summarize.summarize(codex_segment, 1, env={}, runner=FakeRunner())
    first = export.export(store, "reader")
    assert len(first["items"]) == 1
    summarize.summarize(codex_segment, 1, env={"CLAUDNA_SESSION_SUMMARY": "0"})
    assert export.export(store, "reader") == first


@pytest.mark.parametrize("gate", ["private", "off", "capture-off", "recorded"])
def test_codex_respects_opt_out(codex_segment, gate):
    env = {"CLAUDNA_SESSION_SUMMARY": "1"}
    if gate == "private":
        codex_segment.set_private(True)
    elif gate == "capture-off":
        env["CLAUDNA_SESSION_STORE"] = "0"
    elif gate == "off":
        env["CLAUDNA_SESSION_SUMMARY"] = "0"
    else:
        codex_segment.open_session("resume", actor=ACTOR, origin=ORIGIN, transcript_path=None,
                                   summary_enabled=False, agent_cli="codex")
    runner = summarize.CodexRunner("fixture", lambda _: pytest.fail("unexpected request"))
    summarize.summarize(codex_segment, 1, env=env, runner=runner)
    assert "summary.requested" not in events(codex_segment)
    assert not codex_segment.paths.segment(1).summary.exists()


@pytest.mark.parametrize("failure", ["timeout", "interrupted", "write", "missing"])
def test_codex_uncertain_send_never_replays(codex_segment, store, monkeypatch, failure):
    calls = []

    def respond(request):
        calls.append(request)
        if failure == "timeout":
            raise TimeoutError("private-marker")
        if failure == "interrupted" and len(calls) == 1:
            raise SystemExit
        return response()

    runner = summarize.CodexRunner("fixture", respond)
    if failure == "interrupted":
        with pytest.raises(SystemExit):
            summarize.summarize(codex_segment, 1, env={}, runner=runner)
    else:
        with monkeypatch.context() as patch:
            if failure == "write":
                def fail(*args, **kwargs):
                    raise OSError("private-marker")
                patch.setattr("claudna.session_store.store.atomic_write_json", fail)
            result = summarize.summarize(codex_segment, 1, env={}, runner=runner)
            if failure == "missing":
                codex_segment.paths.segment(1).summary.unlink()
            else:
                assert result.startswith("failed:")
    end = codex_segment.boundary(1).last_seal["data"]["end"]
    codex_segment.end_session(end, "other")
    restarted = store.session(codex_segment.sid)
    summarize.summarize(restarted, 1, env={})
    summarize.summarize(restarted, 1, env={}, runner=runner)
    assert len(calls) == 1
    assert "private-marker" not in restarted.paths.lifecycle.read_text()


def test_health_distinguishes_disabled_summary_policies(store):
    from claudna.session_store import health

    for sid, host, preference in (("missing", "codex", True), ("off", "codex", False),
                                  ("legacy", "codex", None), ("private", "codex", True),
                                  ("eligible", "claude", True)):
        h = store.session(sid)
        h.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=None,
                       summary_enabled=preference, agent_cli=host)
        if sid == "private":
            h.set_private(True)
        if host == "codex":
            h.open_segment("session_open", 0)
            h.end_session(0, "other")
            summarize.summarize(h, 1, env={})
    report = health.report(store, env={"CLAUDNA_SESSION_SUMMARY": "0"})
    assert report["automatic_summary_policy"] == {
        "no_provider": 1, "opted_out": 1, "unknown": 1, "eligible": 1,
    }
    assert report["final_segment_summaries"] == {"skipped": 3}


@pytest.mark.parametrize("sealed", [False, True])
def test_codex_recovery_does_not_start_claude(codex_segment, monkeypatch, sealed):
    from claudna.session_store import boundaries, harvest

    def forbidden(*args, **kwargs):
        pytest.fail("unexpected transcript read, spawn or provider call")

    monkeypatch.setattr(boundaries, "spawn_summarizer", forbidden)
    monkeypatch.setattr(summarize, "read_range", forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)
    env = {"CLAUDE_CODE_SESSION_ID": "different-host", "CLAUDNA_SESSION_SUMMARY": "1"}
    if not sealed:
        codex_segment.open_segment("compact", codex_segment.boundary(1).last_seal["data"]["end"])
    assert boundaries.abandon_session(codex_segment, env) == (None if sealed else 2)
    assert events(codex_segment)[-1] == "summary.skipped"
    assert harvest._resummarize(codex_segment, 1, env) == "skipped: disabled"
    assert "summary.requested" not in events(codex_segment)
