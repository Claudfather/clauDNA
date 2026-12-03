"""Harvest, thin slice (spec §7.2): summarized segments' knowledge blocks → draft vault notes.

``session_store harvest`` walks every session, and for each segment with a
completed summary that this harvest hasn't taken yet, writes the segment's
blocks through Claudron's write door — ``claudron capture --stdin --json`` —
where each lands as ``maturity: draft``. Claudron never reads the store;
clauDNA never writes the vault except through ``claudron``.

This is the loop-closing slice, not the full librarian: no plan model and
no risk tiers yet. How each block is written (per claim, or filed under its
subject on Claudron ≥ 0.7.1) is :mod:`.filing`'s. On an engine with ``runs``
every write carries the run's id (:attr:`RunReport.run_id`), so ``claudron
revert-run`` undoes a run whole. What it does hold to:

* **Drafts only, marked as external.** On an engine with ``trust-aware-reads``
  every write is ``source_type: session``, with ``session:<sid>:<seg>`` as its
  ``source_url``: Claudron then withholds it from default reads and shows it
  only in recall's Unverified block. An older engine would refuse ``session``,
  so there it stays ``inline``, tagged :data:`HARVEST_TAG` (Claudron's doctor
  m003 moves those to ``session`` once the engine is upgraded).
* **Never person facts.** ``person`` blocks are held back
  in ``<root>/harvest/held.jsonl``: an other-person fact is high-risk (§7.2)
  and waits for the human digest. Private sessions are never harvested.
* **Claudron's dedup routes, never rejects.** A ``suggest_update`` /
  ``suggest_supersede`` answer writes nothing; it counts as already known.
* **Unknown capabilities, no write.** If ``claudron status`` fails for a
  session's vault, that session waits for the next run: guessing "an old
  engine" would write drafts that read as authored, not external.
* **The cursor moves only after success.** Each session's harvest cursor
  (``consumers.json``, written only through :meth:`SessionHandle.ack`)
  advances past a segment only when every capture for it returned; a failure
  leaves it to the next run.
* **Single-flight and bounded.** A non-blocking lock on
  ``<root>/harvest/lock``, a debounce (:data:`INTERVAL_ENV`, hours), and at
  most :data:`MAX_CAPTURES` blocks per run (a block filed under a new subject
  takes two writes).
* **Liveness.** Every run writes ``<root>/harvest/last_run.json`` and a
  one-line ``<root>/harvest/liveness.txt`` that SessionStart shows.

The ``claudron`` call is behind ``capture`` so tests never touch a vault.
"""

from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping

from claudna.redact import redact_strings

from . import events as ev
from . import schema
from .fsio import atomic_write_json, atomic_write_text, ensure_dir, exclusive_lock, read_json, utc_seconds
from . import claudron
from .claudron import _STATUS, CLAUDRON_ENV, CaptureError, claudron_bin  # noqa: F401 (re-exported)
from .filing import (DRAFT_BANNER, FILING_CAPS, HARVEST_TAG, HOMES_CAP, RUN_CAP, TRUST_CAP, Target, evidence_ref,
                     file_block, one_line, per_claim, short_title)
from .project import (HARVEST_CONSUMER, MAX_ATTEMPTS, abandoned_at, by_segment, harvest_skip, latest_origin,
                      load_lifecycle, session_facts, summary_verdict)
from .store import SessionStore

ENABLE_ENV = "CLAUDNA_HARVEST"
INTERVAL_ENV = "CLAUDNA_HARVEST_INTERVAL_H"
DEFAULT_INTERVAL_H = 6.0
MAX_CAPTURES = 10
CONSUMER = HARVEST_CONSUMER
#: Block homes → Claudron note types. ``person`` is held back (see module doc).
NOTE_TYPES = {"entity": "knowledge", "concept": "knowledge", "project": "knowledge",
              "practice": "knowledge", "decision": "decision"}
#: Stranded summaries harvest re-runs per run (each is one model call, in this detached process).
MAX_RETRIES_PER_RUN = 2
LAST_RUN = "harvest/last_run.json"
IDLE_INTERVAL_H = 1.0


run_claudron_capture = claudron.capture  #: the default capture (tests replace it)


def _skip_reason(root: Path, env: Mapping[str, str], now: float) -> str | None:
    """Why a harvest shouldn't run now, or ``None``: the opt-in, then the debounce.

    Harvest is opt-in: only ``CLAUDNA_HARVEST=1`` turns it on; unset or any other
    value leaves it off. Each session's recorded choice still controls eligibility.
    A run that found nothing to take debounces for :data:`IDLE_INTERVAL_H` only, so
    an early empty run can't hold off the first real one for the whole interval.
    """
    if env.get(ENABLE_ENV) != "1":
        return "disabled"
    try:
        interval_h = float(env.get(INTERVAL_ENV) or DEFAULT_INTERVAL_H)
    except ValueError:
        interval_h = DEFAULT_INTERVAL_H
    last = read_json(root / LAST_RUN) or {}
    if last.get("idle"):
        interval_h = min(interval_h, IDLE_INTERVAL_H)
    started = last.get("started_epoch")
    if isinstance(started, (int, float)) and now - started < interval_h * 3600:
        return "not due"
    return None


def is_due(root: Path, env: Mapping[str, str], now: float | None = None) -> bool:
    """Should SessionStart start a harvest? Not skipped, and ``claudron`` is installed."""
    now = time.time() if now is None else now
    return _skip_reason(root, env, now) is None and shutil.which(claudron_bin(env), path=env.get("PATH")) is not None


def finding_of(block: dict, *, sid: str, index: int, agent_cli: str, project: str | None,
               trust_aware: bool = False, homes: bool = False) -> dict | None:
    """The per-claim ``claudron capture`` JSON for one block, or ``None`` when it is held back.

    The tag namespaces (``home:``, ``asserted-by:``, ``origin:``) are
    provisional until Claudron's tag registry lands (Claudron#200). Provenance
    goes after the claim, never before it: the first body line is the summary
    recall shows. ``trust_aware`` (the engine declares :data:`TRUST_CAP`) marks
    it ``source_type: session``; the tag stays either way, for older readers.
    ``homes`` (the engine declares :data:`HOMES_CAP`) files it under its memory
    home's own type and the subject's ``kind``, instead of ``knowledge``.
    ``agent_cli`` is the session's (``SessionFacts.agent_cli``): a non-Claude
    session's provenance names it (F9), and Claude's reads as it always has.
    """
    note_type = NOTE_TYPES.get(block["home"])
    if note_type is None:
        return None
    if homes:
        note_type = block["home"]
    body = block["claim"]
    if block.get("section_hint"):
        body += f"\n\nSection: {block['section_hint']}"
    source = "session" if agent_cli == ev.DEFAULT_AGENT_CLI else f"{agent_cli} session"  # Claude's line as it was
    body += f"\n\nHarvested from {source} {sid}, segment {index} (asserted by the {block['asserted_by']})."
    finding = {
        "type": note_type,
        "title": DRAFT_BANNER + short_title(f"{block['subject_hint']['name']}: {block['claim']}"),
        "body": body,
        # ``harvest:`` tags are harvest's own markers (``harvest:subject``), never the model's to set.
        "tags": sorted({*(t for t in block.get("tags", []) if not t.startswith("harvest:")),
                        f"home:{block['home']}", f"asserted-by:{block['asserted_by']}", HARVEST_TAG}),
        "source_type": "inline",
    }
    if trust_aware:
        finding.update(source_type="session", source_url=evidence_ref(sid, index, agent_cli))
    if project:
        finding["project"] = project
    if homes and (kind := one_line(block["subject_hint"].get("kind"))):
        finding["kind"] = kind
    return redact_strings(finding)  # defense in depth: the summary was redacted when written


@dataclass
class RunReport:
    """What one harvest run did; persisted as ``last_run.json``."""

    started_epoch: float
    status: str = "ok"  # ok · skipped · error
    reason: str | None = None
    segments: int = 0
    created: int = 0
    filed: int = 0  #: facts (or their evidence) added to a subject draft an earlier write made
    known: int = 0
    held_back: int = 0
    screened: int = 0  #: blocks the instruction screen kept out (claudna.screen): never captured or held
    rejected: int = 0
    retried: int = 0
    gave_up: int = 0
    idle: bool = False
    errors: list[str] = field(default_factory=list)
    sessions: list[str] = field(default_factory=list)  #: sessions a segment was taken from (the ops log's)
    #: Every write this run makes on an engine with ``runs`` carries it: ``claudron revert-run <id>`` undoes them.
    #: The random tail keeps two runs in one second (two hosts on one vault) from sharing an id.
    run_id: str = ""

    def __post_init__(self) -> None:
        self.run_id = self.run_id or (time.strftime("harvest-%Y%m%dT%H%M%SZ", time.gmtime(self.started_epoch))
                                      + "-" + os.urandom(3).hex())

    @property
    def captures(self) -> int:
        return self.created + self.filed + self.known + self.rejected

    @property
    def started_at(self) -> str:
        return utc_seconds(self.started_epoch)

    def as_dict(self) -> dict:
        return {**self.__dict__, "started_at": self.started_at}


def _since_last_seal(events: list[dict]) -> list[dict]:
    seals = [n for n, e in enumerate(events) if e["kind"] == "segment.sealed"]
    return events[seals[-1]:] if seals else events


def _harvest_session(store: SessionStore, sid: str, report: RunReport, capture: Callable[..., str],
                     env: Mapping[str, str], resummarize: Callable[..., str]) -> None:
    handle = store.session(sid)
    through = handle.cursor(CONSUMER)
    if through >= max(handle.paths.segment_indices(), default=0):
        return  # nothing new: skip the lifecycle read (most sessions, most runs)
    from claudna.screen import tripped  # both here, not at the top: off the SessionStart import path

    from . import digest  # here, not at the top: SessionStart imports this module for is_due alone (#387 S5)

    lifecycle = load_lifecycle(handle.paths).events
    facts = session_facts(lifecycle)
    skip = harvest_skip(facts, lifecycle)
    if skip == "no vault":
        report.errors.append(f"{sid}: no vault to route to (none recorded, and its cwd is gone)")
    if skip:
        return
    origin, vault = latest_origin(lifecycle), facts.harvest.get("vault")
    caps = claudron.capabilities(origin.get("cwd"), vault, env)
    if caps is None:
        report.errors.append(f"{sid}: claudron status failed for its vault; left for the next run")
        return
    target = Target(cwd=origin.get("cwd"), env=env, vault=vault, project=origin["repo"],
                    run_id=report.run_id if RUN_CAP in caps else None, capture=capture, homes=HOMES_CAP in caps)
    filing = FILING_CAPS <= caps
    trust_aware, homes = TRUST_CAP in caps, HOMES_CAP in caps
    indices = handle.paths.segment_indices()
    for index in indices:
        if index <= through:
            continue
        if index == indices[-1] and facts.status != "closed":
            return  # the current segment can still be re-sealed and re-summarized: only final ones are taken
        boundary = handle.boundary(index, lifecycle)
        status = boundary.summary["status"]
        summary = read_json(handle.paths.segment(index).summary) if status == "done" else None
        valid = isinstance(summary, dict) and not schema.validate(summary, schema.load("segment-summary"))
        if status == "done" and valid and summary["input"]["range"]["end"] != boundary.last_seal["data"]["end"]:
            status = "stale"  # summarized before a later re-seal: its range misses the tail
        unreadable = status == "done" and not valid  # summary.json missing or invalid: rebuild it (#387 review S3)
        if unreadable:
            status = "stale"
        if status in ("none", "pending", "failed", "stale"):
            if unreadable:  # bounded like any retry: a summary that can never be written mustn't cost a call a run
                attempts = sum(e["kind"] == "summary.requested" for e in _since_last_seal(by_segment(lifecycle)[index]))
                verdict = "give up" if attempts >= MAX_ATTEMPTS else "retry"
            elif status == "stale":
                verdict = "retry"
            else:
                verdict = summary_verdict(by_segment(lifecycle)[index], report.started_epoch,
                                          abandoned_at=abandoned_at(lifecycle))
            if verdict == "give up":
                report.gave_up += 1
                report.errors.append(f"{sid}: seg-{index:03d} was never summarized; skipped by harvest")
                handle.ack(CONSUMER, index)
                continue
            if verdict == "retry" and report.retried < MAX_RETRIES_PER_RUN:
                report.retried += 1
                resummarize(handle, index, env)
                lifecycle = load_lifecycle(handle.paths).events
                boundary = handle.boundary(index, lifecycle)
                status = boundary.summary["status"]
                summary = read_json(handle.paths.segment(index).summary) if status == "done" else None
                valid = isinstance(summary, dict) and not schema.validate(summary, schema.load("segment-summary"))
            if status == "done" and valid and summary["input"]["range"]["end"] != boundary.last_seal["data"]["end"]:
                return  # still behind the last seal: never take a summary that misses the tail
        if status == "skipped":  # final: trivial, gated off, or its transcript is gone — nothing to take
            handle.ack(CONSUMER, index)
            continue
        if status != "done":
            return  # harvest in order: a segment still pending holds the cursor
        if not valid:
            report.errors.append(f"{sid}: seg-{index:03d}/summary.json is missing or invalid; not harvested")
            return  # never step past a segment whose blocks can't be read: the cursor holds
        blocks = [b for b in summary["blocks"] if not tripped(b)]  # a summary written before the screen existed
        report.screened += len(summary["blocks"]) - len(blocks) + _dropped_when_written(lifecycle, index, boundary)
        ref = evidence_ref(sid, index, facts.agent_cli)  # one provenance per segment (F9)
        findings = [(b, finding_of(b, sid=sid, index=index, project=origin["repo"], trust_aware=trust_aware,
                                         homes=homes, agent_cli=facts.agent_cli))
                    for b in blocks]
        wanted = [f for _, f in findings if f is not None]
        if report.captures and report.captures + len(wanted) > MAX_CAPTURES:
            return  # out of budget: the whole segment waits for the next run (a first one always fits)
        for block, finding in ((b, f) for b, f in findings if f is not None):
            def record(answer: dict, block: dict = block) -> None:  # each write, as it lands
                digest.record_capture(store.root, sid=sid, seg=index, block=block, title=answer["title"],
                                      action=answer["action"], path=answer["path"],
                                      vault=answer.get("vault", vault), run_id=target.run_id)

            outcome = file_block(block, finding, ref=ref, target=target, record=record) if filing \
                else per_claim(finding, target, record)
            setattr(report, outcome, getattr(report, outcome) + 1)  # created · filed · known · rejected
        for block, _ in (pair for pair in findings if pair[1] is None):
            root = claudron.vault_root(origin.get("cwd"), vault, env)  # the root captures record: one name per vault
            digest.record_held(store.root, sid=sid, seg=index, block=block, vault=str(root) if root else vault)
            report.held_back += 1
        report.segments += 1
        if sid not in report.sessions:
            report.sessions.append(sid)
        handle.ack(CONSUMER, index)


def _dropped_when_written(lifecycle: list[dict], index: int, boundary) -> int:
    """Blocks the screen dropped from segment ``index``'s current summary as it was written (``summary.screened``)."""
    job = boundary.summary.get("job_id")
    return sum(e["data"]["blocks_dropped"] for e in lifecycle
               if e["kind"] == "summary.screened" and e.get("seg") == index and e["data"].get("job_id") == job)


def _resummarize(handle, index: int, env: Mapping[str, str]) -> str:
    from . import summarize  # only a run with a stranded summary needs it

    return summarize.summarize(handle, index, env=env)


def harvest(store: SessionStore, *, env: Mapping[str, str] = os.environ,
            capture: Callable[..., str] | None = None, force: bool = False,
            resummarize: Callable[..., str] | None = None) -> RunReport:
    """One harvest run over every session in ``store``; see the module doc.

    ``capture`` and ``resummarize`` default to the real ``claudron`` and
    summarizer, resolved at call time so tests can stub them module-wide.
    """
    capture = capture or run_claudron_capture
    resummarize = resummarize or _resummarize
    report = RunReport(started_epoch=time.time())
    if env.get(ENABLE_ENV) != "1" and not force:  # --force runs one on request, whatever the switch
        report.status, report.reason = "skipped", "disabled"
        return report
    home = ensure_dir(store.root / "harvest")
    with exclusive_lock(home / "lock", blocking=False) as taken:
        if not taken:
            report.status, report.reason = "skipped", "another harvest is running"
            return report
        reason = None if force else _skip_reason(store.root, env, report.started_epoch)
        if reason:
            report.status, report.reason = "skipped", reason
            return report
        try:
            for sid in store.session_ids():
                try:
                    _harvest_session(store, sid, report, capture, env, resummarize)
                except CaptureError as exc:
                    report.status = "error"
                    report.errors.append(f"{sid}: {exc}")
                    break  # claudron is unhappy: stop, keep every cursor where it is
                except Exception as exc:  # noqa: BLE001 — one bad session must not stop the run or hide it
                    report.errors.append(f"{sid}: {type(exc).__name__}: {str(exc)[:120]}")
                if report.captures >= MAX_CAPTURES:
                    break
        finally:  # every run leaves its record, so a crash is seen and the debounce still holds
            try:  # the digest's own SessionStart line (phase 5): its failure is this run's error, not every run's
                from . import digest

                digest.write_review_line(store.root)
            except Exception as exc:  # noqa: BLE001 — recorded in last_run.json, which still gets written below
                report.errors.append(f"review line: {type(exc).__name__}: {str(exc)[:120]}")
            report.idle = report.segments == 0 and not report.errors
            atomic_write_json(store.root / LAST_RUN, report.as_dict())
            atomic_write_text(home / "liveness.txt", liveness_line(report) + "\n")
    return report


def liveness_line(report: RunReport) -> str:
    """The one line SessionStart shows about the last harvest run."""
    head = f"clauDNA harvest {report.started_at[:16].replace('T', ' ')}Z"
    if report.status == "error":
        return f"{head}: FAILED — {report.errors[0][:160]} (drafts written before it: {report.created})"
    parts = [f"{report.created} new draft(s)"]
    if report.filed:
        parts.append(f"{report.filed} fact(s) filed under existing subjects")
    if report.known:
        parts.append(f"{report.known} already known")
    if report.held_back:
        parts.append(f"{report.held_back} person fact(s) held for review")
    if report.screened:
        parts.append(f"{report.screened} withheld as instruction-like")
    if report.rejected:
        parts.append(f"{report.rejected} rejected")
    if report.retried:
        parts.append(f"{report.retried} summary retried")
    if report.gave_up:
        parts.append(f"{report.gave_up} segment(s) never summarized")
    line = f"{head}: {', '.join(parts)} from {report.segments} segment(s)"
    return line + (f"; problem: {report.errors[0][:160]}" if report.errors else "")
