"""The segment summarizer (spec §7.1): a sealed segment's transcript slice → ``seg-NNN/summary.json``.

Runs out of band, as its own process (``session_store summarize <sid> <seg>``),
spawned detached by the hook that sealed the segment. One run:

1. **Gates.** Records ``summary.skipped`` and stops when
   :func:`project.summary_gate` says so — the session is private, summaries
   are switched off (``CLAUDNA_SESSION_SUMMARY=0``), or its recorded choice is
   off. New sessions default on; historical sessions retain their prior gate.
   It also stops when the transcript is gone, or
   the slice holds no prose.
2. **Idempotence.** Stops without an event when a ``done`` summary already
   covers the same transcript range with the same prompt version — checked
   before anything is read, since the transcript is append-only. One runner
   per segment: a second one finds the segment's lock taken and leaves, and
   the holder re-reads the seal after each pass, so a re-seal is not lost.
3. **One model call.** Only Claude sessions automatically use
   ``claude -p`` with its own fresh ``--session-id``, no
   tools, no MCP servers, no settings (``--setting-sources ""``, so neither
   clauDNA's nor any other plugin's hooks fire in the child), the instructions
   in the system prompt, the transcript on stdin as untrusted data, and the
   output held to the schema's ``model_output`` by ``--json-schema``.
4. **Validation, then the write.** The result is checked against
   ``segment-summary.schema.json`` before it is written atomically; then
   ``summary.completed`` makes it visible. Any failure records ``summary.failed``.

The hook applies the same gate before it spawns a worker (so a gated-off
session never starts one); the worker re-checks it for direct CLI calls. The
model call is behind ``runner`` so tests never spawn ``claude``.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
import uuid
from pathlib import Path
from typing import Callable, Mapping

from claudna.redact import redact_strings, redact_text
from claudna.screen import screen_summary

from . import rollup, schema
from .fsio import read_json
from .paths import CHILD_ENV
from .project import (automatic_summary_available, by_segment, codex_attempts_exhausted, load_lifecycle,
                      private_segment, segment_transcript_paths, session_facts, summary_gate)
from .store import SessionHandle
from .summary_provider import CodexRunner, SummarizerError
from .transcript import Turn, read_range, render

SCHEMA_ID = "claudna.segment-summary/1"
PROMPT_FILE = Path(__file__).resolve().parent / "prompts" / "segment-summary.md"
PROMPT_VERSION = "segment-summary/2"
MODEL_ENV = "CLAUDNA_SUMMARY_MODEL"
CLAUDE_ENV = "CLAUDNA_CLAUDE_BIN"
DEFAULT_MODEL = "haiku"
TIMEOUT_S = 180
#: Most recent characters of the slice the model sees; older turns are cut first.
INPUT_LIMIT = 120_000
#: Passes one worker makes when the segment is re-sealed under it (see :func:`summarize`).
MAX_PASSES = 3


def run_claude(system_prompt: str, dialogue: str, output_schema: dict, model: str,
               env: Mapping[str, str]) -> tuple[dict, float | None]:
    """One isolated, tool-less ``claude -p`` call returning schema-shaped JSON and its cost."""
    cmd = [
        env.get(CLAUDE_ENV) or "claude", "-p",
        "--session-id", str(uuid.uuid4()), "--no-session-persistence",
        "--setting-sources", "", "--tools", "", "--strict-mcp-config",
        "--model", model, "--output-format", "json",
        "--system-prompt", system_prompt, "--json-schema", json.dumps(output_schema),
    ]
    child_env = {**env, CHILD_ENV: "1"}
    attrs = [a for a in child_env.get("OTEL_RESOURCE_ATTRIBUTES", "").split(",")
             if a and a.partition("=")[0].strip() != "claudna.role"]
    child_env["OTEL_RESOURCE_ATTRIBUTES"] = ",".join([*attrs, "claudna.role=summarizer"])
    child_env.pop("CLAUDE_CODE_SESSION_ID", None)  # never let the child inherit this session's id
    try:
        proc = subprocess.run(cmd, input=dialogue, capture_output=True, text=True,
                              timeout=TIMEOUT_S, env=child_env)
    except FileNotFoundError as exc:
        raise SummarizerError(f"claude not found: {exc}", retryable=False) from exc
    except subprocess.TimeoutExpired as exc:
        raise SummarizerError(f"claude timed out after {TIMEOUT_S}s", retryable=True) from exc
    try:
        envelope = json.loads(proc.stdout)
    except ValueError as exc:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or [""]
        raise SummarizerError(f"claude exited {proc.returncode}: {tail[0][:150]}", retryable=True) from exc
    if not isinstance(envelope, dict) or envelope.get("is_error") or \
            not isinstance(envelope.get("structured_output"), dict):
        subtype = envelope.get("subtype") if isinstance(envelope, dict) else type(envelope).__name__
        raise SummarizerError(f"claude returned no structured output ({subtype})", retryable=True)
    return envelope["structured_output"], envelope.get("total_cost_usd")


def _open_request(handle: SessionHandle, index: int) -> str | None:
    """The job id of segment ``index``'s request no ``completed``/``failed``/``skipped`` has answered yet."""
    summary = handle.boundary(index).summary
    return summary.get("job_id") if summary["status"] == "pending" else None


def summarize(handle: SessionHandle, index: int, *, env: Mapping[str, str] = os.environ,
              runner: Callable[..., tuple[dict, float | None]] | None = None) -> str:
    """Summarize sealed segment ``index``; return what happened (see the module doc)."""
    with handle.segment_lock(index) as lock:
        if lock == "missing":
            return f"ignored: no segment {index}"
        if lock == "busy":
            return "ignored: another summarizer holds the segment"
        # A re-seal while this run holds the lock (a blocked compaction, then
        # /compact again) starts a worker that finds the lock taken and leaves.
        # The seal is appended before that spawn, so re-reading it after a pass
        # catches the later range. Bounded, so a re-seal loop can't pin a worker.
        for _ in range(MAX_PASSES):
            try:
                outcome, end = _summarize_once(handle, index, env=env, runner=runner)
            except Exception as exc:  # noqa: BLE001 — any worker failure is recorded, so harvest can retry it
                # Under the request it ends, if one is open: a separate id would count as another attempt and
                # give up after 2 real tries instead of MAX_ATTEMPTS (#387 review).
                codex = isinstance(runner, CodexRunner)
                error = "summary worker failure" if codex else f"{type(exc).__name__}: {exc}"
                handle.record_summary(index, "summary.failed", {
                    "job_id": _open_request(handle, index) or "worker-error",
                    "error": error, "retryable": not codex})
                return f"failed: {error}"
            if end is None or handle.boundary(index).last_seal["data"]["end"] == end:
                break
        return outcome


FINGERPRINT_ROOM = 380  #: under the event's 400-character cap, so the list is never cut mid-hash


def _whole(fingerprints) -> str:
    """Comma-joined fingerprints that fit :data:`FINGERPRINT_ROOM`, then ``+N`` for the ones that don't."""
    kept, rest = [], 0
    for fp in fingerprints:
        if rest or len(",".join([*kept, fp])) > FINGERPRINT_ROOM:
            rest += 1
        else:
            kept.append(fp)
    return ",".join(kept) + (f",+{rest}" if rest else "")


def _screened_data(job_id: str, screened: list[dict]) -> dict:
    """Record what the screen took out: counts, pattern ids, fingerprints; never the text."""
    return {
        "job_id": job_id,
        "blocks_dropped": sum(f["kind"] == "block" for f in screened),
        "strings_withheld": sum(f["kind"] == "string" for f in screened),
        "patterns": ",".join(sorted({p for f in screened for p in f["patterns"]})),
        "fingerprints": _whole(f["fingerprint"] for f in screened),
    }


def _summarize_once(handle: SessionHandle, index: int, *, env: Mapping[str, str],
                    runner: Callable[..., tuple[dict, float | None]] | None) -> tuple[str, int | None]:
    """One pass, under the segment's lock: ``(outcome, the seal end it worked from)``."""
    seg = handle.paths.segment(index)
    lifecycle = load_lifecycle(handle.paths).events
    boundary = handle.boundary(index, lifecycle)
    if not boundary.sealed:
        return f"ignored: segment {index} is not sealed", None
    facts = session_facts(lifecycle)
    codex = isinstance(runner, CodexRunner)
    codex_session = facts.agent_cli == "codex"
    if codex or codex_session:
        if env.get("CLAUDNA_SESSION_STORE") == "0":
            return "ignored: capture disabled", None
        bucket = by_segment(lifecycle)[index]
        # A later session preference cannot make a previously private range public.
        if private_segment(bucket):
            return "ignored: private segment", None
    reason = summary_gate(facts, env)
    if reason and (facts.private or not codex_session):
        return _skip(handle, index, reason), None
    path = segment_transcript_paths(lifecycle)[index]
    start, end = boundary.start or 0, boundary.last_seal["data"]["end"]
    wanted = {"transcript_path": path, "range": {"start": start, "end": end}}
    previous = read_json(seg.dir / "summary.json")
    if boundary.summary["status"] == "done" and isinstance(previous, dict) and \
            (codex_session or previous.get("producer", {}).get("prompt_version") in
             (PROMPT_VERSION, PROMPT_VERSION + "-codex")) and \
            {k: previous.get("input", {}).get(k) for k in wanted} == wanted and \
            not schema.validate(previous, schema.load("segment-summary")):  # an invalid one is rebuilt (harvest S3)
        return "ignored: already summarized", end  # the transcript is append-only: same range, same input
    if reason:
        return _skip(handle, index, reason), None
    if codex and codex_attempts_exhausted(bucket, end):
        return "ignored: no further summary attempts", end
    # Direct workers and harvest can run under a different host. Preserve a
    # completed artifact above, then decide before reading any transcript.
    if runner is None:
        if not automatic_summary_available(facts):
            return _skip(handle, index, "disabled"), end
        runner = run_claude
    if not path:
        return _skip(handle, index, "no_transcript"), end
    try:
        turns = read_range(Path(path), start, end, agent_cli=facts.agent_cli)
    except (FileNotFoundError, NotADirectoryError):
        return _skip(handle, index, "no_transcript"), end
    if not any(t.role == "user" for t in turns):
        return _skip(handle, index, "trivial"), end

    # Redact each turn before render cuts the oldest text: a cut through a secret
    # could leave a tail no pattern matches. The redactor is pattern-based, so this
    # stops the credential shapes it knows; the output is redacted again below.
    # A lone surrogate (invalid UTF-8 in the transcript) is replaced, not fatal.
    dialogue = render([Turn(t.role, redact_text(t.text)) for t in turns], limit=INPUT_LIMIT)
    dialogue = dialogue.encode("utf-8", "replace").decode("utf-8")
    version = PROMPT_VERSION + "-codex" if codex else PROMPT_VERSION
    sha = hashlib.sha256(f"{version}\n{dialogue}".encode()).hexdigest()
    job_id = str(uuid.uuid4())
    if not handle.record_summary(index, "summary.requested", {"job_id": job_id}):
        return "skipped: private", None
    model = runner.model if codex else env.get(MODEL_ENV) or DEFAULT_MODEL
    full = schema.load("segment-summary")
    began = time.monotonic()
    try:
        prompt = PROMPT_FILE.read_text()
        if codex:
            prompt = prompt.replace(PROMPT_VERSION, version).replace("a Claude Code session", "a coding session")
            prompt = prompt.replace("on stdin", "as input")
        output, cost = runner(prompt, dialogue, full["$defs"]["model_output"], model, env)
        duration_ms = int((time.monotonic() - began) * 1000)
        # The model's part is checked on its own first, then redacted (it can echo
        # a secret the input redaction missed), and provenance is merged last so
        # no key the model returns can stand in for it.
        problems = schema.validate(output, full["$defs"]["model_output"])
        if problems:
            if codex:
                raise SummarizerError("invalid summary", retryable=False)
            raise SummarizerError("invalid summary: " + "; ".join(problems[:3]), retryable=True)
        output, screened = screen_summary(output)  # instructions out before anything reads it (claudna.screen)
        artifact = {
            **redact_strings(output),
            "schema": SCHEMA_ID, "sid": handle.sid, "index": index,
            "input": {**wanted, "sha256": sha, "turns": len(turns)},
            "producer": {"model": model, "prompt_version": version, "duration_ms": duration_ms,
                         "cost_usd": cost},
        }
        problems = schema.validate(artifact, full)
        if problems:
            if codex:
                raise SummarizerError("invalid summary", retryable=False)
            raise SummarizerError("invalid summary: " + "; ".join(problems[:3]), retryable=True)
    except SummarizerError as exc:
        if not handle.record_summary(index, "summary.failed",
                                     {"job_id": job_id, "error": str(exc), "retryable": exc.retryable}):
            return "skipped: private", None
        return f"failed: {exc}", end
    logged = time.time()  # a rollup written after this counts the summary: discard() keeps it
    completion = {"job_id": job_id, "artifact": f"{seg.dir.name}/summary.json",
                  "input_sha256": sha, "duration_ms": duration_ms}
    if not handle.record_summary(index, "summary.completed", completion, artifact=artifact,
                                 screened=_screened_data(job_id, screened) if screened else None):
        return "skipped: private", None
    try:
        rollup.refresh(handle.paths)  # §6.7: the session rollup follows every completed segment
    except Exception:  # noqa: BLE001 — the summary is done; a failed rollup must not log summary.failed after it
        # Stale now: `session show` computes a missing rollup, `rebuild` rewrites it.
        rollup.discard(handle.paths, written_before=logged)
    return f"summarized: {len(artifact['blocks'])} block(s)", end


def _skip(handle: SessionHandle, index: int, reason: str) -> str:
    handle.record_summary(index, "summary.skipped", {"reason": reason})
    return f"skipped: {reason}"
