"""Tests for the rollup (rollup.py, spec §6.7) and the readers (readers.py, spec §8).

What these guard:

* **The rollup's merge rules.** Title, intent and outcome come from the latest
  segment; arc, done, blocks and procedures are a deduplicated union keeping
  ``from_seg``; in_progress and next are the latest segment's only. A stale
  ``done`` summary (the segment was re-sealed) is left out, and what a retired
  segment contributed survives it.
* **Readers are read-only and trust only valid projections.** A missing or
  corrupt ``session.json`` is folded from the log; nothing is written.
* **list / show / timeline / failures** return what the store holds, filtered
  and ordered as documented, and the CLI prints it as text or JSON.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest
from conftest import ACTOR, ORIGIN, complete_segment, rewrite_log, segment_summary

from claudna.session_store import events as ev
from claudna.session_store import readers, retention, rollup
from claudna.session_store.cli import main
from claudna.session_store.fsio import append_jsonl, exclusive_lock

BLOCK_A = {"home": "entity", "subject_hint": {"name": "staging DB", "kind": "service", "aliases": []},
           "claim": "The staging DB resets nightly.", "asserted_by": "user", "tags": []}
BLOCK_B = {"home": "entity", "subject_hint": {"name": "CI", "kind": "service", "aliases": []},
           "claim": "CI runs on Python 3.9 too.", "asserted_by": "agent", "tags": []}


def summary(sid, index, *, title, blocks, end, **kw):
    return segment_summary(sid, index, blocks, title=title, end=end, **kw)


def session_with(store, sid, segments, *, repo="webapp", bot=None, close=True):
    """``segments``: a list of (summary kwargs or None) — None leaves that segment unsummarized."""
    h = store.session(sid)
    actor = {**ACTOR, "kind": "bot", "bot_name": bot} if bot else ACTOR
    h.open_session("startup", actor=actor, origin={**ORIGIN, "repo": repo}, transcript_path="/t.jsonl")
    for i, kw in enumerate(segments, 1):
        h.open_segment("session_open" if i == 1 else "compact", (i - 1) * 100)
        h.seal_segment(i * 100, "precompact")
        if kw is not None:
            complete_segment(h, i, summary(sid, i, end=i * 100, **kw))
    if close:
        h.close_session("other")
    return h


class TestRollup:
    def test_the_merge_rules(self, store):
        h = session_with(store, "s1", [
            {"title": "first", "blocks": [BLOCK_A], "done": ["wrote the test"], "next_": ["old next"]},
            {"title": "second", "blocks": [BLOCK_A, BLOCK_B], "done": ["Wrote  the TEST", "shipped"],
             "next_": ["new next"], "outcome": "partial"},
        ])
        doc = rollup.refresh(h.paths)
        f = doc["fields"]
        assert (f["title"], f["outcome"]) == ("second", "partial")
        assert [b["claim"] for b in f["blocks"]] == [BLOCK_A["claim"], BLOCK_B["claim"]]
        assert [b["from_seg"] for b in f["blocks"]] == [1, 2]
        assert [d["text"] for d in f["done"]] == ["wrote the test", "shipped"]  # normalized dedup
        assert f["next"] == [{"text": "new next"}]  # latest only, no from_seg
        assert (doc["segments"], doc["through_seg"]) == ([1, 2], 2)
        assert json.loads(rollup.rollup_path(h.paths).read_text()) == doc

    def test_a_stale_done_summary_is_left_out(self, store):
        h = session_with(store, "s1", [{"title": "t", "blocks": [BLOCK_A]}], close=False)
        h.seal_segment(150, "precompact")  # re-sealed: the summary covers only [0, 100)
        assert rollup.refresh(h.paths) is None

    def test_nothing_to_roll_up(self, store):
        h = session_with(store, "s1", [None])
        assert rollup.refresh(h.paths) is None and not rollup.rollup_path(h.paths).exists()

    def test_a_retired_segments_contribution_survives(self, store):
        h = session_with(store, "s1", [{"title": "a", "blocks": [BLOCK_A]}, {"title": "b", "blocks": [BLOCK_B]}])
        retention.retire(h, [(1, "acked")])  # archives seg-001's summary, then removes its directory
        assert not h.paths.segment(1).dir.exists() and h.paths.archived_summary(1).is_file()
        doc = json.loads(rollup.rollup_path(h.paths).read_text())
        assert [b["claim"] for b in doc["fields"]["blocks"]] == [BLOCK_A["claim"], BLOCK_B["claim"]]
        assert doc["segments"] == [1, 2]

    def test_a_stale_summary_is_not_archived_on_retirement(self, store):
        h = session_with(store, "s1", [{"title": "stale", "blocks": [BLOCK_A]}], close=False)
        h.seal_segment(150, "precompact")  # re-sealed: the summary covers only [0, 100)
        h.close_session("other")
        assert retention.retire(h, [(1, "age")]) == [(1, "age")]
        assert not h.paths.archived_summary(1).exists() and rollup.refresh(h.paths) is None

    def test_a_segment_a_summarizer_holds_is_left_for_later(self, store):
        h = session_with(store, "s1", [{"title": "a", "blocks": [BLOCK_A]}, None])
        with exclusive_lock(h.paths.segment(1).summarize_lock):
            assert retention.retire(h, [(1, "acked")]) == []
        assert h.paths.segment(1).dir.is_dir()

    def test_show_computes_a_missing_rollup_without_writing_it(self, store):
        h = session_with(store, "s1", [{"title": "t", "blocks": [BLOCK_A]}])
        rollup.rollup_path(h.paths).unlink(missing_ok=True)
        assert readers.show(store, "s1")["rollup"]["fields"]["title"] == "t"
        assert not rollup.rollup_path(h.paths).exists()

    def test_the_summarizer_refreshes_it(self, store, tmp_path):
        from claudna.session_store import summarize
        from test_session_store_summarize import DIALOGUE, FakeRunner, OPTED_IN, write_transcript

        path = tmp_path / "t.jsonl"
        write_transcript(path, DIALOGUE)
        h = store.session("s2")
        h.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=str(path), harvest=OPTED_IN)
        h.open_segment("session_open", 0)
        h.seal_segment(path.stat().st_size, "precompact")
        summarize.summarize(h, 1, env={}, runner=FakeRunner())
        assert json.loads(rollup.rollup_path(h.paths).read_text())["fields"]["title"] == "Fix the flaky auth test"


class TestReaders:
    @pytest.mark.parametrize("opened,modified,keep", [
        ("00.000", 1_500, True),   # lifecycle written exactly at the cutoff
        ("01.500", 0, True),       # opened exactly at the cutoff
        ("00.000", 1_499, False),  # both earlier, even in the same second
    ])
    def test_since_uses_open_or_lifecycle_time(self, store, monkeypatch, opened, modified, keep):
        monkeypatch.setattr(ev, "now_ts", lambda: f"2000-01-01T00:00:{opened}Z")
        h = session_with(store, "sample", [])
        stamp = 946684800 * 10**9 + modified * 10**6
        os.utime(h.paths.lifecycle, ns=(stamp, stamp))
        rows = readers.list_sessions(store, since="2000-01-01T00:00:01.500Z")
        assert [row["sid"] for row in rows] == (["sample"] if keep else [])

    def test_failure_cutoff_uses_event_time_when_log_mtime_is_rounded(self, store, monkeypatch):
        monkeypatch.setattr(ev, "now_ts", lambda: "2000-01-01T00:00:01.500Z")
        h = session_with(store, "sample", [], close=False)
        h.open_segment("session_open", 0)
        h.append("tool.failed", {"tool": "tool", "signature": "sample failure", "exit_code": 1})
        os.utime(h.paths.segment(1).events, (946684801, 946684801))
        assert [row["sid"] for row in readers.failures(store, since="2000-01-01T00:00:01.500Z")] == ["sample"]

    @pytest.mark.parametrize("view", ["list", "failures"])
    def test_since_reports_a_stat_failure_after_privacy_checks(self, store, monkeypatch, view):
        blocked = set()
        for sid in ("visible", "private"):
            h = session_with(store, sid, [None], close=False)
            h.open_segment("compact", 100)
            h.append("tool.failed", {"tool": "tool", "signature": "failure in readable segment", "exit_code": 1})
            if sid == "private":
                h.set_private(True)
            blocked.add(h.paths.lifecycle if view == "list" else h.paths.segment(1).events)
        stat = Path.stat

        def deny_stat(path, *args, **kwargs):
            if path in blocked:
                raise PermissionError("fixture access denied")
            return stat(path, *args, **kwargs)

        monkeypatch.setattr(Path, "stat", deny_stat)
        unreadable = []
        reader = readers.list_sessions if view == "list" else readers.failures
        rows = reader(store, since="2000-01-01", unreadable=unreadable)
        assert [row["sid"] for row in rows] == (["visible"] if view == "failures" else [])
        assert unreadable == ["visible"]

    @pytest.mark.parametrize("recovery", ["current", "missing-projection", "damaged-lifecycle"])
    def test_segment_read_error_keeps_readable_sibling_failures(self, store, monkeypatch, recovery):
        h = session_with(store, "sample", [None], close=False)
        h.paths.segment(1).events.touch()
        h.open_segment("compact", 100)
        h.append("tool.failed", {"tool": "tool", "signature": "readable failure", "exit_code": 1})
        if recovery == "missing-projection":
            h.paths.session_json.unlink()
        elif recovery == "damaged-lifecycle":
            with h.paths.lifecycle.open("a") as log:
                log.write("torn tail\n")
        original = Path.read_bytes

        def read_bytes(path):
            if path == h.paths.segment(1).events:
                raise PermissionError("unreadable segment")
            return original(path)

        monkeypatch.setattr(Path, "read_bytes", read_bytes)
        unreadable = []
        failures = readers.failures(store, since="2000-01-01", unreadable=unreadable)
        assert [row["seg"] for row in failures] == [2]
        assert unreadable == ["sample"]

    def test_list_is_newest_first_and_filters(self, store):
        session_with(store, "old", [None], repo="api")
        session_with(store, "new", [{"title": "the new one", "blocks": []}], repo="webapp", bot="scout")
        rollup.refresh(store.session("new").paths)
        rows = readers.list_sessions(store)
        assert rows[0]["opened_at"] >= rows[1]["opened_at"] and {r["sid"] for r in rows} == {"new", "old"}
        assert [r["sid"] for r in readers.list_sessions(store, repo="api")] == ["old"]
        assert [r["sid"] for r in readers.list_sessions(store, bot="scout")] == ["new"]
        assert next(r for r in rows if r["sid"] == "new")["title"] == "the new one"
        assert readers.list_sessions(store, since="2999-01-01") == []

    def test_a_corrupt_projection_is_folded_from_the_log_and_never_written(self, store):
        h = session_with(store, "s1", [None, None])
        h.paths.session_json.write_text("{ not json")
        (row,) = readers.list_sessions(store)
        assert (row["status"], row["segments"]) == ("closed", 2)
        assert h.paths.session_json.read_text() == "{ not json"

    def test_show_has_lineage_segments_and_the_rollup(self, store):
        h = session_with(store, "s1", [{"title": "t", "blocks": [BLOCK_A]}])
        h.link_child("s2")
        rollup.refresh(h.paths)
        doc = readers.show(store, "s1")
        assert doc["session"]["children"] == ["s2"] and [s["index"] for s in doc["segments"]] == [1]
        assert doc["rollup"]["fields"]["title"] == "t"
        with pytest.raises(LookupError):
            readers.show(store, "nope")

    def test_the_timeline_merges_both_logs_in_order(self, store):
        """Activity written while the segment is open, then the seal: in order, tie or no tie (#387 review B1)."""
        h = store.session("s1")
        h.open_session("startup", actor=ACTOR, origin={**ORIGIN, "repo": "webapp"}, transcript_path="/t.jsonl")
        h.open_segment("session_open", 0)
        h.append("prompt.submitted", {"prompt_id": "p", "chars": 3})
        h.append("tool.failed", {"tool": "Bash", "signature": "Bash: boom", "exit_code": 1})
        h.seal_segment(100, "precompact")
        h.close_session("other")
        kinds = [e["kind"] for e in readers.timeline(store, "s1")]
        assert kinds == ["session.opened", "segment.opened", "prompt.submitted", "tool.failed", "segment.sealed",
                         "session.closed"]
        assert all(a["ts"] <= b["ts"] for a, b in zip(readers.timeline(store, "s1"), readers.timeline(store, "s1")[1:]))

    def test_failures_group_by_signature_across_sessions(self, store):
        for sid in ("a", "b"):
            h = session_with(store, sid, [None], close=False)
            h.append("tool.failed", {"tool": "Bash", "signature": "Bash: gh: not logged in", "exit_code": 4,
                                     "tool_use_id": f"toolu_{sid}"})
        store.session("a").append("tool.failed", {"tool": "Bash", "signature": "Bash: other", "exit_code": 1})
        (top, other) = readers.failures(store, group=True)
        assert (top["signature"], top["count"], top["sessions"], top["exit_codes"]) == \
            ("Bash: gh: not logged in", 2, 2, [4])
        assert top["last"]["tool_use_id"] in ("toolu_a", "toolu_b") and other["count"] == 1
        assert [r["signature"] for r in readers.failures(store, "b")] == ["Bash: gh: not logged in"]

    @pytest.mark.parametrize("since, ok", [("30m", True), ("7d", True), ("12h", True), ("2w", True),
                                           ("2026-01-01", True), ("yesterday", False), ("15s", False)])
    def test_since(self, since, ok):
        if ok:
            assert readers.since_cutoff(since).endswith("Z")
        else:
            with pytest.raises(ValueError, match=r"--since takes 30m, 12h, 7d, 2w, or an ISO date/time"):
                readers.since_cutoff(since)

    @pytest.mark.parametrize("since, minutes", [("15m", 15), ("2h", 120), ("1d", 1440), ("1w", 10080)])
    def test_since_units(self, since, minutes):
        now = 1_800_000_000.0
        expected = datetime.fromtimestamp(now - minutes * 60, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        assert readers.since_cutoff(since, now=now) == expected

    def test_since_help_matches_the_parser(self):
        from claudna.session_store import cli as cli_mod
        assert cli_mod._SINCE_HELP == readers.SINCE_HELP


class TestCli:
    @pytest.mark.parametrize("seconds", ["-1", "nan", "inf"])
    def test_wait_closed_rejects_invalid_timeouts(self, store, capsys, seconds):
        s = store.session("s1")
        s.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=None)
        assert main(["show", "s1", "--root", str(store.root), "--wait-closed", seconds]) == 1
        assert "finite, nonnegative" in capsys.readouterr().err

    def test_wait_closed_does_not_reuse_a_pre_resume_close(self, store, capsys):
        s = store.session("s1")
        s.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=None)
        s.end_session(0, "other")
        s.open_session("resume", actor=ACTOR, origin=ORIGIN, transcript_path=None)
        assert main(["show", "s1", "--root", str(store.root), "--wait-closed", "0"]) == 1
        assert "still open" in capsys.readouterr().err

    def test_wait_closed_rechecks_a_resume_during_readback(self, store, capsys, monkeypatch):
        s = store.session("s1")
        s.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=None)
        s.end_session(0, "other")
        original = readers.session_doc

        def resume_before_readback(paths, lifecycle):
            s.open_session("resume", actor=ACTOR, origin=ORIGIN, transcript_path=None)
            return original(paths, lifecycle)

        monkeypatch.setattr(readers, "session_doc", resume_before_readback)
        assert main(["show", "s1", "--root", str(store.root), "--wait-closed", "0"]) == 1
        assert "still open" in capsys.readouterr().err

    def test_the_verbs_print_text_and_json(self, store, capsys):
        h = session_with(store, "s1", [{"title": "the title", "blocks": [BLOCK_A]}], close=False)
        h.append("tool.failed", {"tool": "Bash", "signature": "Bash: boom", "exit_code": 1})
        rollup.refresh(h.paths)
        root = ["--root", str(store.root)]
        assert main(["list", *root]) == 0 and "the title" in capsys.readouterr().out
        assert main(["show", "s1", *root]) == 0 and BLOCK_A["claim"] in capsys.readouterr().out
        assert main(["timeline", "s1", *root]) == 0 and "tool.failed" in capsys.readouterr().out
        assert main(["failures", "--group", *root]) == 0 and "1x" in capsys.readouterr().out
        assert main(["failures", "--json", *root]) == 0
        assert json.loads(capsys.readouterr().out)[0]["signature"] == "Bash: boom"

    def test_an_unknown_session_is_an_error(self, store, capsys):
        assert main(["show", "nope", "--root", str(store.root)]) == 1
        assert "no session nope" in capsys.readouterr().err


def test_a_summarizer_for_a_retired_segment_is_ignored(store):
    from claudna.session_store import summarize

    h = session_with(store, "s1", [{"title": "a", "blocks": [BLOCK_A]}])
    retention.retire(h, [(1, "age")])
    assert summarize.summarize(h, 1, runner=lambda *a, **k: pytest.fail("no model call")) == "ignored: no segment 1"


def test_rebuild_regenerates_a_lost_rollup(store, capsys):
    h = session_with(store, "s1", [{"title": "a", "blocks": [BLOCK_A]}])
    rollup.rollup_path(h.paths).unlink(missing_ok=True)
    assert main(["rebuild", "s1", "--root", str(store.root)]) == 0
    capsys.readouterr()
    assert json.loads(rollup.rollup_path(h.paths).read_text())["fields"]["title"] == "a"


def test_a_rollup_with_nothing_left_to_roll_up_is_removed(store):
    h = session_with(store, "s1", [{"title": "a", "blocks": [BLOCK_A]}], close=False)
    assert rollup.refresh(h.paths) is not None
    h.seal_segment(150, "precompact")  # re-sealed: the only summary is stale now
    assert rollup.refresh(h.paths) is None and not rollup.rollup_path(h.paths).exists()


def test_a_failed_refresh_after_a_summary_drops_the_stale_rollup(store, tmp_path, monkeypatch):
    from claudna.session_store import summarize
    from test_session_store_summarize import DIALOGUE, FakeRunner, OPTED_IN, write_transcript

    path = tmp_path / "t.jsonl"
    write_transcript(path, DIALOGUE)
    h = store.session("s1")
    h.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path=str(path), harvest=OPTED_IN)
    h.open_segment("session_open", 0)
    h.seal_segment(path.stat().st_size, "precompact")
    rollup.rollup_path(h.paths).write_text(json.dumps({"schema": rollup.ROLLUP_SCHEMA, "stale": True}))

    def broken(paths, lifecycle=None):
        raise OSError("disk full")

    monkeypatch.setattr(rollup, "refresh", broken)
    assert summarize.summarize(h, 1, env={}, runner=FakeRunner()).startswith("summarized")
    assert not rollup.rollup_path(h.paths).exists()
    kinds = [json.loads(line)["kind"] for line in h.paths.lifecycle.read_text().splitlines()]
    assert kinds[-1] == "summary.completed"


def test_a_valid_projection_behind_its_log_is_refolded(store):
    """A lost refresh (a hook killed between its append and re-projection) leaves session.json valid but
    stale; readers check its watermark, so the session still reads as closed."""
    from claudna.session_store import events as ev
    from claudna.session_store.fsio import append_jsonl

    h = session_with(store, "s1", [None], close=False)
    append_jsonl(h.paths.lifecycle, ev.make_event("session.closed", "s1", {"reason": "other"}))  # no refresh
    assert json.loads(h.paths.session_json.read_text())["status"] == "open"  # the file is stale
    assert readers.show(store, "s1")["session"]["status"] == "closed"
    assert [r["status"] for r in readers.list_sessions(store)] == ["closed"]


def test_a_timestamp_tie_is_broken_by_meaning_not_by_log(store):
    """The two logs share no sequence number: on a millisecond tie, openings come first, then activity,
    then what ends it — so a close never shows before the last thing done in the session."""
    h = session_with(store, "s1", [None], close=False)
    h.append("tool.failed", {"tool": "Bash", "signature": "Bash: x", "exit_code": 1})
    h.close_session("other")
    ts = "2026-01-01T00:00:00.000Z"  # every event of both logs on one millisecond
    for log in (h.paths.lifecycle, h.paths.segment(1).events):
        rewrite_log(log, lambda events: [{**e, "ts": ts} for e in events])
    kinds = [e["kind"] for e in readers.timeline(store, "s1")]
    assert kinds == ["session.opened", "segment.opened", "tool.failed", "segment.sealed", "session.closed"]


def test_a_lost_refresh_after_a_seal_refolds_the_segments_too(store):
    """segment.json's own watermark covers only its activity log: a seal whose refresh was lost leaves it
    valid, current by that measure, and wrong. A stale session.json is the signal to refold every segment."""
    from claudna.session_store import events as ev
    from claudna.session_store.fsio import append_jsonl

    h = session_with(store, "s1", [None], close=False)
    h.open_segment("compact", 100)  # seg-002, open
    append_jsonl(h.paths.lifecycle, ev.make_event("segment.sealed", "s1", {"end": 200, "sealed_by": "precompact",
                                                                           "trigger": "auto"}, seg=2))  # no refresh
    assert json.loads(h.paths.segment(2).segment_json.read_text())["status"] == "open"  # stale on disk
    assert [s["status"] for s in readers.show(store, "s1")["segments"]] == ["sealed", "sealed"]


def test_a_tie_keeps_each_logs_own_order(store):
    """One step can seal a segment and open the next on one millisecond: the seal still shows first, the
    sealed segment's last activity before it, and the new segment's activity after its opening."""
    h = store.session("s1")
    h.open_session("startup", actor=ACTOR, origin=ORIGIN, transcript_path="/t.jsonl")
    h.open_segment("session_open", 0)
    h.append("tool.failed", {"tool": "Bash", "signature": "Bash: x", "exit_code": 1})
    h.open_segment("compact", 100)  # seals seg-001 (its PreCompact missed) and opens seg-002 under one lock
    h.append("tool.failed", {"tool": "Bash", "signature": "Bash: y", "exit_code": 1})
    ts = "2026-01-01T00:00:00.000Z"
    for log in (h.paths.lifecycle, h.paths.segment(1).events, h.paths.segment(2).events):
        rewrite_log(log, lambda events: [{**e, "ts": ts} for e in events])
    rows = [(e["kind"], e["seg"]) for e in readers.timeline(store, "s1")]
    assert rows == [("session.opened", None), ("segment.opened", 1), ("tool.failed", 1), ("segment.sealed", 1),
                    ("segment.opened", 2), ("tool.failed", 2)]



def test_a_segment_opening_never_precedes_activity_still_in_the_previous_segment(store):
    """An async hook can land in seg-001 after its seal, on the millisecond seg-002 opens (#387 review)."""
    h = session_with(store, "s1", [None], close=False)
    h.open_segment("compact", 100)
    append_jsonl(h.paths.segment(1).events, ev.make_event(
        "tool.failed", "s1", {"tool": "Bash", "signature": "Bash: late", "exit_code": 1}, seg=1))
    ts = "2026-01-01T00:00:00.000Z"
    for log in (h.paths.lifecycle, h.paths.segment(1).events):
        rewrite_log(log, lambda events: [{**e, "ts": ts} for e in events])
    rows = [(e["kind"], e["seg"]) for e in readers.timeline(store, "s1")]
    assert rows.index(("tool.failed", 1)) < rows.index(("segment.opened", 2))


def test_a_clock_step_never_reorders_a_log_against_itself(store):
    h = session_with(store, "s1", [None])
    stepped = ["2026-01-01T00:00:05.000Z", "2026-01-01T00:00:01.000Z"]  # the clock went back mid-session
    rewrite_log(h.paths.lifecycle, lambda es: [{**e, "ts": stepped[min(n, 1)]} for n, e in enumerate(es)])
    kinds = [e["kind"] for e in readers.timeline(store, "s1") if e["log"] == "lifecycle"]
    assert kinds == [json.loads(line)["kind"] for line in h.paths.lifecycle.read_text().splitlines()]



def test_private_sessions_stay_out_of_cross_session_views(store):
    """#387 review S6: a private session's titles and signatures must not reach another session's prose."""
    for sid in ("pub", "priv"):
        h = session_with(store, sid, [None], close=False)
        h.append("tool.failed", {"tool": "Bash", "signature": f"Bash: {sid} host", "exit_code": 1})
    store.session("priv").set_private(True)
    assert [r["sid"] for r in readers.list_sessions(store)] == ["pub"]
    assert {r["sid"] for r in readers.list_sessions(store, include_private=True)} == {"pub", "priv"}
    assert [g["signature"] for g in readers.failures(store, group=True)] == ["Bash: pub host"]
    assert len(readers.failures(store, group=True, include_private=True)) == 2
    assert len(readers.failures(store, "priv")) == 1  # named explicitly: read


def test_an_unreadable_session_is_skipped_not_fatal(store, monkeypatch):
    """#387 review S7: one root-owned session (sudo claude) mustn't break the readers for every session."""
    from claudna.session_store import project

    session_with(store, "ok", [None])
    session_with(store, "bad", [None])
    real = project.session_doc

    def doc(paths, *a, **k):
        if paths.sid == "bad":
            raise PermissionError(13, "Permission denied")
        return real(paths, *a, **k)

    monkeypatch.setattr(readers, "session_doc", doc)
    unreadable = []
    assert [r["sid"] for r in readers.list_sessions(store, unreadable=unreadable)] == ["ok"] and unreadable == ["bad"]


def test_artifact_only_and_pre_open_remnants_never_enter_global_readers(store):
    from claudna.session_store.fsio import ensure_dir

    owned = store.session("artifact-only")
    artifacts = ensure_dir(owned.paths.dir / "artifacts")
    (artifacts / "handoff.md").write_text("private working notes")
    partial = store.session("partial-session")
    ensure_dir(partial.paths.dir)
    partial.paths.lifecycle.write_text("")

    unreadable = []
    assert readers.list_sessions(store, unreadable=unreadable) == []
    assert unreadable == ["partial-session"]
    with pytest.raises(LookupError):
        readers.show(store, "artifact-only")
    assert readers.failures(store) == []


def test_private_malformed_session_identity_stays_out_of_global_diagnostics(store, monkeypatch):
    from claudna.session_store import store as store_module

    h = session_with(store, "private-damaged", [None])
    h.set_private(True)
    with h.paths.lifecycle.open("a") as log:
        log.write("torn tail\n")

    def unreadable_activity(*args):
        raise PermissionError("recovery scan unavailable")

    monkeypatch.setattr(store_module, "load_activity", unreadable_activity)

    unreadable = []
    assert readers.list_sessions(store, unreadable=unreadable) == []
    assert unreadable == []
    assert readers.failures(store, unreadable=unreadable) == []
    assert unreadable == []
