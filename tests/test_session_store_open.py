"""``open`` (open_work.py): what is still open in every folder with a saved handoff.

Every store, folder and handoff here is made up. Sessions open through the
SessionStart hook and save through ``handoff-write``, as they do on Claude Code,
so the pointers and the recorded openings are the store's own.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from conftest import CLI_ENV, fire

from claudna.session_store import boundaries, continuity, events, open_work
from claudna.session_store.cli import main

pytestmark = pytest.mark.usefixtures("quiet_hooks")

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc).timestamp()
ROBIN = {**CLI_ENV, "BOT_ID": "robin", "BOT_NAME": "robin", "FLEET_NAME": "garden"}
WREN = {**CLI_ENV, "BOT_ID": "wren", "BOT_NAME": "wren", "FLEET_NAME": "garden"}


def document(folder, saved: str, steps=(), questions=()) -> str:
    def section(name, lines):
        return f"## {name}\n" + "".join(f"- {line}\n" for line in lines) + "\n" if lines else ""
    return (f"---\ncwd: {folder}\nlast_updated: {saved}\nschema_version: 2\n---\n\n## State\nbranch: main\n\n"
            f"## Activity\n- 2026-11-01T08:00:00Z — a finished thing\n\n"
            f"{section('Open Questions', questions)}{section('Next Steps', steps)}")


def start(store, sid, folder, env=CLI_ENV, host="claude"):
    """Open a session in ``folder``, as the SessionStart hook does."""
    opened = {"session_id": sid, "transcript_path": str(folder / f"{sid}.jsonl"), "cwd": str(folder)}
    boundaries.handle("SessionStart", {**opened, "source": "startup"}, store=store, env=env,
                      host=boundaries.HOSTS[host])


@pytest.fixture
def save(store, monkeypatch, capsys):
    """Open a session in ``folder`` and save its handoff there."""
    def run(sid, folder, *steps, opened=None, saved="2026-11-19T12:00:00Z", questions=(), env=CLI_ENV, host="claude",
            publish="published"):
        folder.mkdir(parents=True, exist_ok=True)
        with monkeypatch.context() as clock:
            if opened:
                clock.setattr(events, "now_ts", lambda: opened)
            start(store, sid, folder, env, host)
        variable = {"claude": "CLAUDE_SESSION_ID", "codex": "CODEX_THREAD_ID"}[host]
        monkeypatch.setenv(variable, sid)
        monkeypatch.setattr(sys, "stdin", io.StringIO(document(folder, saved, steps, questions)))
        assert main(["handoff-write", "--session", sid, "--host", host, "--root", str(store.root), "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["publish"]["status"] == publish
        monkeypatch.delenv(variable)
        return store.session(sid)
    return run


@pytest.fixture
def take_over(store, monkeypatch):
    """Open a session in ``folder`` that takes its handoff over from a file there."""
    def run(sid, folder, *steps, opened="2026-11-18T09:00:00.000Z", saved="2026-11-18T09:01:00Z", started=True):
        source = folder / ".claude" / "session.md"
        source.parent.mkdir(parents=True)
        source.write_text(document(folder, saved, steps))
        with monkeypatch.context() as patch:
            patch.setattr(events, "now_ts", lambda: opened)
            patch.setenv("CLAUDE_SESSION_ID", sid)
            if started:
                start(store, sid, folder)
            else:
                continuity.write_context(store, current_sid=sid, host="claude", scope=f"workspace:{folder}",
                                         privacy="public")
            taken = continuity.import_legacy(store, current_sid=sid, host="claude", scope=f"workspace:{folder}",
                                             workflow="session", source=source, decision="initial",
                                             source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                                             content=source.read_text())
        assert taken["status"] == "found" and steps[0] in taken["handoff_path"].read_text()
        return store.session(sid)
    return run


def lines(store, env=CLI_ENV, **filters) -> list[str]:
    return open_work.render(open_work.open_work(store, env, now=NOW, **filters))


def left_out(store, env=CLI_ENV, **filters) -> dict:
    left = open_work.open_work(store, env, now=NOW, **filters)["left_out"]
    return {reason: number for reason, number in left.items() if number}


def git_folder(path: Path) -> Path:
    path.mkdir(parents=True)
    (path / "HEAD").write_text("ref: refs/heads/main\n")
    return path


def points_to(folder: Path, place: Path) -> Path:
    folder.mkdir(parents=True)
    (folder / ".git").write_text(f"gitdir: {place}\n")
    return folder


def worktree(git: Path, folder: Path) -> Path:
    """A linked worktree as Git lays one out, without running Git."""
    linked = git_folder(git / "worktrees" / folder.name)
    (linked / "commondir").write_text("../..\n")
    return points_to(folder, linked)


def test_each_folder_shows_its_open_items_newest_first(store, tmp_path, save):
    shop, notes = tmp_path / "web-shop", tmp_path / "notes-api"
    save("notes", notes, "2026-10-18T12:00:00Z — Move the export", saved="2026-10-19T12:00:00Z")
    save("shop", shop, *(f"2026-11-{day}T11:00:00Z — step {day}" for day in (15, 16, 17, 18, 19)),
         questions=("2026-11-17T12:00:00Z — Which rate applies? [pin]", "an undated question",
                    "2026-11-20T10:00:00Z — Who signs? (stale-flagged 2026-11-20)"))

    assert lines(store) == [
        "Open work in 2 repositories, newest first, as last saved:",
        "",
        f"web-shop  {shop}  saved 2026-11-19",
        "  next: step 19 (1 day old)",
        "  next: step 18 (2 days old)",
        "  next: step 17 (3 days old)",
        "  question: Who signs? (under a day old)",
        "  question: an undated question",
        "",
        f"notes-api  {notes}  saved 2026-10-19, old: 32 days",
        "  next: Move the export (33 days old)",
        "",
        "Left out: 2 next steps, 1 question. To see one whole: /claudna:session resume in its folder.",
    ]


@pytest.mark.parametrize("saved, old", [("2026-11-06T12:00:00Z", False), ("2026-11-06T11:59:59Z", True)])
def test_a_handoff_is_old_after_more_than_fourteen_days(store, tmp_path, save, saved, old):
    save("one", tmp_path / "app", "go on", saved=saved)
    assert open_work.open_work(store, CLI_ENV, now=NOW)["repositories"][0]["old"] is old


@pytest.mark.parametrize("content", [
    document("/work", "2026-11-19T12:00:00Z", ("one", "two", "three", "four"), ("five", "six", "seven")),
    "## Next Steps\n- a\n## Next Steps (later)\n- b\n* no\n  - no\n### Else\n- no\n#Next Steps\n- c\n",
    "## Next Steps\n- a\u2028- no\x0b- no\r\n- b\n<!-- host begin -->\n- no\n<!-- host end -->\n- no\n",
    "## Open Questions\n<!-- a note -->\n- a\n-no\n- \n",
    "nothing here\n",
])
def test_the_same_bullets_as_the_session_start_briefing(tmp_path, content):
    hook = (ROOT / "plugin-hooks/session-start.sh").read_text(encoding="utf-8")
    function = hook[hook.index("    recent_bullets() {"):hook.index("    NEXT_STEPS=$(recent_bullets")]
    saved = tmp_path / "handoff.md"
    saved.write_bytes(content.encode("utf-8"))
    for section, limit in (("Next Steps", open_work.NEXT_STEPS), ("Open Questions", open_work.QUESTIONS)):
        shown = subprocess.run(["/bin/bash", "-c", f'{function}\nrecent_bullets "$1" "$2"', "_", section, str(limit)],
                               env={"PATH": "/usr/bin:/bin", "HANDOFF": str(saved)}, capture_output=True, check=True)
        newest = open_work.bullets(content, section)[::-1][:limit]
        assert shown.stdout.decode("utf-8") == "".join(f"{line}\n" for line in newest)
        assert f'recent_bullets "{section}" {limit})' in hook


def test_a_person_sees_the_handoffs_of_people_and_only_a_count_of_the_rest(store, tmp_path, save):
    save("mine", tmp_path / "app", "for a person")
    save("robin", tmp_path / "bots" / "robin", "for robin", env=ROBIN)
    save("wren", tmp_path / "bots" / "wren", "for wren", env=WREN)
    shown = "\n".join(lines(store))
    assert "for a person" in shown and "robin" not in shown and "wren" not in shown
    assert left_out(store) == {"bots": 2}
    assert "Left out: 2 handoffs by bots." in shown


def test_a_bot_sees_its_own_and_a_count_of_the_rest(store, tmp_path, save):
    save("mine", tmp_path / "app", "for a person")
    save("robin", tmp_path / "bots" / "robin", "for robin", env=ROBIN)
    save("wren", tmp_path / "bots" / "wren", "for wren", env=WREN)
    save("namesake", tmp_path / "elsewhere", "for its namesake", env={**ROBIN, "FLEET_NAME": "orchard"})
    shown = "\n".join(lines(store, ROBIN))
    assert "for robin" in shown and not any(text in shown for text in ("a person", "wren", "namesake"))
    assert left_out(store, ROBIN) == {"others": 3}
    assert "Left out: 3 handoffs by others." in shown


def test_a_session_a_bot_and_a_person_opened_is_shown_to_neither(store, tmp_path, save):
    save("both", tmp_path / "app", "from the bot", env=ROBIN)
    fire(store, "SessionStart", "both", tmp_path / "app", source="resume", env=CLI_ENV)
    assert len([e for e in continuity.load_lifecycle(store.session("both").paths).events
                if e["kind"] == "session.opened"]) == 2
    assert left_out(store) == {"bots": 1}
    assert left_out(store, ROBIN) == {"others": 1}


def test_a_handoff_whose_writer_was_not_recorded_is_only_counted(store, tmp_path, monkeypatch):
    folder = tmp_path / "app"
    folder.mkdir()
    monkeypatch.setenv("CODEX_THREAD_ID", "unrecorded")
    scope = f"workspace:{folder}"
    continuity.write_handoff(store, current_sid="unrecorded", host="codex",
                             content=document(folder, "2026-11-19T12:00:00Z", ("from nobody knows whom",)))
    continuity.write_context(store, current_sid="unrecorded", host="codex", scope=scope, privacy="public")
    continuity.publish_reference(store, current_sid="unrecorded", host="codex", scope=scope, kind="handoff",
                                 workflow="session", relative_path="handoff.md")
    assert lines(store) == ["No open work found.", "", "Left out: 1 handoff without a recorded writer."]
    shutil.rmtree(folder)
    assert left_out(store) == {"unrecorded": 1}
    context = store.session("unrecorded").paths.dir / continuity.CONTEXT_PATH
    context.write_text(context.read_text().replace('"public"', '"private"'))
    assert left_out(store) == {}


@pytest.mark.parametrize("gone", [False, True])
@pytest.mark.parametrize("damaged", [False, True])
def test_a_private_session_leaves_no_trace(store, tmp_path, save, gone, damaged):
    handle = save("secret", tmp_path / "app", "a private step")
    assert "a private step" in "\n".join(lines(store))
    handle.set_private(True)
    if damaged:
        with handle.paths.lifecycle.open("ab") as log:
            log.write(b"not an event\n")
    if gone:
        shutil.rmtree(tmp_path / "app")
    assert lines(store) == lines(type(store)(tmp_path / "empty")) == [open_work.NONE_SAVED]


def test_two_sessions_in_one_folder_show_the_one_that_resume_opens(store, tmp_path, save):
    folder = tmp_path / "app"
    save("first", folder, "from the first", saved="2026-11-18T12:00:00Z")
    save("second", folder, "from the second")
    index = continuity._read_index(store, {"kind": "workspace", "value": str(folder)})
    assert [ref["native_sid"] for ref in index["refs"]] == ["second"]
    assert lines(store)[2:4] == [f"app  {folder}  saved 2026-11-19", "  next: from the second"]
    assert left_out(store) == {}


def test_a_folder_with_two_workflow_names_shows_the_newest_that_can_be_read(store, tmp_path, save, monkeypatch):
    folder = tmp_path / "app"
    first = save("first", folder, "from the first", saved="2026-11-18T12:00:00Z")
    second = save("second", folder, "from the second")
    monkeypatch.setenv("CLAUDE_SESSION_ID", "first")
    continuity.publish_reference(store, current_sid="first", host="claude", scope=f"workspace:{folder}", kind="handoff",
                                 workflow="release", relative_path="handoff.md")
    start(store, "third", folder)
    monkeypatch.setenv("CLAUDE_SESSION_ID", "third")
    resumed = continuity.resolve_predecessor(store, current_sid="third", host="claude", scope=f"workspace:{folder}")
    assert resumed.status == "ambiguous"
    assert "  next: from the second" in lines(store) and left_out(store) == {"older": 1}
    second.paths.handoff.unlink()
    assert "  next: from the first" in lines(store) and left_out(store) == {"unreadable": 1}
    first.paths.handoff.unlink()
    assert left_out(store) == {"unreadable": 2}


TAKEN = "2026-11-10T08:00:00Z — from the file"
MANY = [f"2026-11-18T{hour:02}:{minute:02}:00Z — from the file" for hour in range(9, 14) for minute in range(60)]


def test_a_handoff_from_a_session_that_took_one_over_from_a_file_is_only_counted(store, tmp_path, save, take_over):
    folder = tmp_path / "app"
    taker = take_over("taker", folder, TAKEN)
    assert lines(store) == ["No open work found.", "", "Left out: 1 handoff from a session that took one over from a "
                            "file, or a copy of one (`resume` in its folder shows it)."]
    save("taker", folder, TAKEN, "2026-11-18T10:00:00Z — a step added later", saved="2026-11-18T10:01:00Z")
    save("two", tmp_path / "other", "go on")
    assert left_out(store) == {"from_a_file": 1} and "file" not in "".join(lines(store)[:-1])
    assert left_out(store, WREN) == {"others": 2}
    taker.set_private(True)
    assert left_out(store) == {}


def test_a_copy_of_one_is_counted_until_its_session_saves_an_item_of_its_own(store, tmp_path, save, take_over):
    folder, own = tmp_path / "app", "2026-11-18T12:30:00Z — a step of its own"
    take_over("taker", folder, TAKEN)
    save("first", folder, TAKEN, opened="2026-11-18T10:00:00.000Z", saved="2026-11-18T10:01:00Z")
    assert left_out(store) == {"from_a_file": 1}
    save("second", folder, TAKEN, opened="2026-11-18T11:00:00.000Z", saved="2026-11-18T11:01:00Z")
    save("second", folder, TAKEN, saved="2026-11-18T12:00:00Z")
    assert left_out(store) == {"from_a_file": 1}
    save("second", folder, TAKEN, own, saved="2026-11-18T12:31:00Z")
    assert "  next: a step of its own (1 day old)" in lines(store) and left_out(store) == {}
    save("third", folder, TAKEN, own, opened="2026-11-18T13:00:00.000Z", saved="2026-11-18T13:01:00Z")
    assert "  next: a step of its own (1 day old)" in lines(store) and left_out(store) == {}


def test_a_copy_stays_counted_whatever_the_sessions_before_it_save_later(store, tmp_path, save, take_over):
    folder, later = tmp_path / "app", "2026-11-18T10:30:00Z — a step added later"
    take_over("taker", folder, TAKEN)
    save("taker", folder, TAKEN, later, saved="2026-11-18T10:31:00Z")
    save("first", folder, TAKEN, later, opened="2026-11-18T11:00:00.000Z", saved="2026-11-18T11:01:00Z")
    save("second", folder, TAKEN, later, opened="2026-11-18T12:00:00.000Z", saved="2026-11-18T12:01:00Z")
    save("first", folder, "2026-11-18T13:00:00Z — a step of its own", saved="2026-11-18T13:01:00Z", publish="conflict")
    assert left_out(store) == {"from_a_file": 1}
    store.session("taker").paths.handoff.unlink()
    assert left_out(store) == {"from_a_file": 1}


def test_a_copy_made_while_the_session_before_it_goes_on_is_counted(store, tmp_path, save, take_over):
    folder, later = tmp_path / "app", "2026-11-18T10:30:00Z — a step added later"
    take_over("taker", folder, TAKEN)
    with pytest.MonkeyPatch.context() as clock:
        clock.setattr(events, "now_ts", lambda: "2026-11-18T10:00:00.000Z")
        start(store, "next", folder)
    save("taker", folder, TAKEN, later, saved="2026-11-18T10:31:00Z")
    save("next", folder, TAKEN, later, saved="2026-11-18T10:40:00Z")
    assert left_out(store) == {"from_a_file": 1}


def test_an_item_dated_ahead_does_not_make_a_copy_a_session_s_own(store, tmp_path, save, take_over):
    folder, ahead = tmp_path / "app", "2026-11-18T10:30:00Z — from the file, dated ahead"
    take_over("taker", folder, ahead)
    save("first", folder, ahead, opened="2026-11-18T10:00:00.000Z", saved="2026-11-18T10:01:00Z")
    assert left_out(store) == {"from_a_file": 1}
    save("second", folder, ahead, opened="2026-11-18T11:00:00.000Z", saved="2026-11-18T11:01:00Z")
    assert left_out(store) == {"from_a_file": 1}


def test_a_copy_of_a_file_with_many_dates_is_counted_until_an_item_with_a_new_one(store, tmp_path, save, take_over):
    folder = tmp_path / "app"
    take_over("taker", folder, *MANY)
    save("first", folder, *MANY, opened="2026-11-18T10:00:00.000Z", saved="2026-11-18T10:05:00Z")
    assert left_out(store) == {"from_a_file": 1}
    save("first", folder, *MANY, saved="2026-11-18T10:30:00Z")
    assert left_out(store) == {"from_a_file": 1}
    save("second", folder, *MANY, opened="2026-11-18T11:00:00.000Z", saved="2026-11-18T11:05:00Z")
    save("first", folder, TAKEN, saved="2026-11-18T11:10:00Z", publish="conflict")
    save("second", folder, *MANY, saved="2026-11-18T11:30:00Z")
    assert left_out(store) == {"from_a_file": 1}
    save("second", folder, *MANY, "2026-11-18T11:40:30Z — a step of its own", saved="2026-11-18T11:41:00Z")
    assert "  next: a step of its own (2 days old)" in lines(store)


def test_a_copy_of_a_file_with_many_dates_is_counted_when_the_handoff_before_it_is_gone(store, tmp_path, save,
                                                                                        take_over):
    folder = tmp_path / "app"
    taker = take_over("taker", folder, *MANY)
    save("first", folder, *MANY, opened="2026-11-18T10:00:00.000Z", saved="2026-11-18T10:05:00Z")
    taker.paths.handoff.unlink()
    assert left_out(store) == {"from_a_file": 1}


def test_a_copy_of_one_taken_over_without_a_session_start_is_counted_until_an_item_of_its_own(store, tmp_path, save,
                                                                                              take_over):
    folder = tmp_path / "app"
    take_over("taker", folder, *MANY, started=False)
    assert left_out(store) == {"unrecorded": 1}
    save("next", folder, *MANY, opened="2026-11-18T10:00:00.000Z", saved="2026-11-18T10:05:00Z")
    save("next", folder, *MANY, saved="2026-11-18T10:30:00Z")
    assert left_out(store) == {"from_a_file": 1}
    save("next", folder, *MANY, "2026-11-18T10:40:30Z — a step of its own", saved="2026-11-18T10:41:00Z")
    assert "  next: a step of its own (2 days old)" in lines(store)


def test_a_copy_of_one_whose_session_lost_its_opening_is_counted_until_an_item_of_its_own(store, tmp_path, save,
                                                                                          take_over):
    folder, earlier = tmp_path / "app", "2026-11-18T10:30:00Z — a step of the session before"
    take_over("taker", folder, TAKEN)
    first = save("first", folder, TAKEN, earlier, opened="2026-11-18T10:00:00.000Z", saved="2026-11-18T10:31:00Z")
    save("second", folder, TAKEN, earlier, opened="2026-11-18T11:00:00.000Z", saved="2026-11-18T11:01:00Z")
    assert left_out(store) == {}
    first.paths.lifecycle.unlink()
    assert left_out(store) == {"from_a_file": 1}
    save("second", folder, TAKEN, earlier, "2026-11-18T11:30:00Z — a step of its own", saved="2026-11-18T11:31:00Z")
    assert "  next: a step of its own (2 days old)" in lines(store) and left_out(store) == {}


def test_a_start_record_that_leads_back_to_its_own_session_ends_the_search(store, tmp_path, save):
    folder = tmp_path / "app"
    save("one", folder, "an earlier step")
    record = save("two", folder, "a step").paths.dir / continuity.START_PATH
    named = json.loads(record.read_text())
    named["reference_hash"] = continuity.reference_hash(open_work._pointer("two"))
    record.write_text(json.dumps(named))
    assert "  next: a step" in lines(store) and left_out(store) == {}


def test_a_handoff_from_codex_is_marked(store, tmp_path, save):
    save("one", tmp_path / "app", "go on", host="codex", env={})
    assert lines(store)[2:4] == [f"app  {tmp_path / 'app'}  Codex  saved 2026-11-19", "  next: go on"]


def test_worktrees_and_subfolders_count_as_their_repository(store, tmp_path, save):
    main_folder = tmp_path / "web-shop"
    git = git_folder(main_folder / ".git")
    save("main", main_folder, "from the main folder", saved="2026-11-17T12:00:00Z")
    save("sub", main_folder / "docs", "from a subfolder", saved="2026-11-16T12:00:00Z")
    tree = worktree(git, tmp_path / "trees" / "coupons")
    save("tree", tree, "from the worktree", saved="2026-11-18T12:00:00Z")

    shown = lines(store)
    assert shown[2:4] == [f"web-shop  {tree}  saved 2026-11-18", "  next: from the worktree"]
    assert left_out(store) == {"older": 2}
    assert left_out(store, repo="web-shop") == {"older": 2}
    store.session("tree").set_private(True)
    assert lines(store)[2:4] == [f"web-shop  {main_folder}  saved 2026-11-17", "  next: from the main folder"]
    assert left_out(store) == {"older": 1}


def test_worktrees_of_a_bare_repository_belong_together(tmp_path):
    found = set()
    for name, expected in (("shop.git", "shop.git"), ("shop/.bare", "shop"), ("home/.vim", "home"),
                           ("home/.shell", "home")):
        bare = git_folder(tmp_path / name)
        both = {open_work.repository(worktree(bare, tmp_path / "trees" / name / number)) for number in ("one", "two")}
        assert [shown for _, shown in both] == [expected]
        found |= both
    assert len(found) == 4  # two repositories in one place stay apart


def test_a_repository_whose_git_folder_lies_elsewhere_and_its_worktree_belong_together(tmp_path):
    site = tmp_path / "site"
    modules = git_folder(site / ".git") / "modules"
    found = {open_work.repository(site)}
    # two submodules, one of them in a folder named "worktrees", and a repository with a separate Git folder
    for folder, place in ((site / "theme", modules / "theme"), (site / "worktrees/docs", modules / "worktrees/docs"),
                          (tmp_path / "tool", tmp_path / "git" / "tool")):
        points_to(folder, git_folder(place))
        assert open_work.repository(folder)[1] == folder.name
        assert open_work.repository(folder) == open_work.repository(worktree(place, tmp_path / "trees" / folder.name))
        found.add(open_work.repository(folder))
    assert len(found) == 4


def test_a_git_file_that_names_nothing_leaves_the_folder_on_its_own(tmp_path):
    git_folder(tmp_path / "site" / ".git")
    for number, text in enumerate(("", "gitdir: ", "gitdir: nowhere", "gitdir: ../site/.git/worktrees/gone", "\0",
                                   "gitdir: \0")):
        folder = tmp_path / f"app-{number}"
        folder.mkdir()
        (folder / ".git").write_text(text)
        assert open_work.repository(folder) == (str(folder), folder.name)


def test_a_folder_that_is_gone_is_counted(store, tmp_path, save):
    save("one", tmp_path / "app", "go on")
    save("two", tmp_path / "old", "never again")
    shutil.rmtree(tmp_path / "old")
    shown = "\n".join(lines(store))
    assert "go on" in shown and "never again" not in shown
    assert left_out(store) == {"folder_gone": 1}


def a_link_in_its_place(folder):
    folder.rename(folder.with_name("moved"))
    folder.symlink_to(folder.with_name("moved"))
    return folder.unlink


def a_file_in_its_place(folder):
    folder.rename(folder.with_name("moved"))
    folder.write_text("a file\n")
    return folder.unlink


def no_way_in(folder):
    folder.parent.chmod(0)
    return lambda: folder.parent.chmod(0o700)


def only_an_artifact(handle, index):
    stored = json.loads(index.read_text())
    stored["refs"] = [{**ref, "kind": "artifact", "relative_path": "artifacts/plan.md"} for ref in stored["refs"]]
    index.write_text(json.dumps(stored))


def not_shared(handle, index):
    handle.set_private(True)


@pytest.mark.skipif(os.geteuid() == 0, reason="root enters a mode-0000 directory")
@pytest.mark.parametrize("change", [None, only_an_artifact, not_shared])
@pytest.mark.parametrize("replace", [a_link_in_its_place, a_file_in_its_place, no_way_in])
def test_a_replaced_folder_counts_the_handoffs_that_its_pointers_name(store, tmp_path, save, replace, change):
    folder = tmp_path / "work" / "app"
    handle = save("one", folder, "go on")
    if change:
        change(handle, next((store.root / "continuity").glob("*/index.json")))
    restore = replace(folder)
    try:
        if change:
            assert lines(store) == lines(store, WREN) == [open_work.NONE_SAVED]
        else:
            assert left_out(store) == left_out(store, repo="app") == {"unreadable": 1}
            assert left_out(store, repo="moved") == {}
            assert left_out(store, WREN) == {"others": 1}
    finally:
        restore()


def break_index(store, handle, folder):
    next((store.root / "continuity").glob("*/index.json")).write_text("{")


def break_handoff(store, handle, folder):
    handle.paths.handoff.write_text("no header\n")


def undecodable_handoff(store, handle, folder):
    handle.paths.handoff.write_bytes(handle.paths.handoff.read_bytes() + b"\xff\n")


def lose_handoff(store, handle, folder):
    handle.paths.handoff.unlink()


def link_handoff(store, handle, folder):
    outside = folder / "outside.md"
    handle.paths.handoff.rename(outside)
    handle.paths.handoff.symlink_to(outside)


def link_index(store, handle, folder):
    index = next((store.root / "continuity").glob("*/index.json"))
    index.rename(folder / "index.json")
    index.symlink_to(folder / "index.json")


def move_index(store, handle, folder):
    directory = next((store.root / "continuity").glob("*/index.json")).parent
    directory.rename(directory.parent / ("0" * 64))


@pytest.mark.parametrize("damage", [break_index, break_handoff, undecodable_handoff, lose_handoff, link_handoff,
                                    link_index, move_index])
def test_one_that_cannot_be_read_is_counted_and_the_rest_is_shown(store, tmp_path, save, damage):
    damage(store, save("bad", tmp_path / "bad", "unseen"), tmp_path / "bad")
    save("good", tmp_path / "good", "go on")
    shown = "\n".join(lines(store))
    assert "go on" in shown and "unseen" not in shown
    assert left_out(store) == {"unreadable": 1}
    assert "Left out: 1 handoff that could not be read." in shown


def test_text_from_a_handoff_is_written_out_and_cut(store, tmp_path, save):
    save("one", tmp_path / "app", "2026-11-19T12:00:00Z — a\x1b[31mb\rLeft out: nothing.\u202ec\u2028d",
         "x" * (open_work.ITEM_LENGTH + 1), "y" * open_work.ITEM_LENGTH)
    items = [item["text"] for item in open_work.open_work(store, CLI_ENV, now=NOW)["repositories"][0]["next_steps"]]
    assert items == ["y" * open_work.ITEM_LENGTH, "x" * (open_work.ITEM_LENGTH - 1) + "…",
                     r"a\x1b[31mb\rLeft out: nothing.\u202ec\u2028d"]


def test_marks_are_taken_off_the_end_of_an_item(store, tmp_path, save):
    save("one", tmp_path / "app", "go on [pin]", "go on (stale-flagged 2026-11-20) [pin]", "keep [pin] this")
    assert [line for line in lines(store) if "next" in line] == ["  next: keep [pin] this", "  next: go on",
                                                                 "  next: go on"]
    gap = " " * 40_000
    save("one", tmp_path / "app", f"a{gap}b [pin]", f"go on [pin]{gap}", f"{'c' * 150}{' ' * 190}[pin]")
    assert [line for line in lines(store) if "next" in line] == [f"  next: {'c' * 150}", "  next: go on [pin]",
                                                                 "  next: a…"]


def test_filters(store, tmp_path, save):
    save("new", tmp_path / "new", "one", saved="2026-11-19T12:00:00Z")
    save("mid", tmp_path / "mid", "two", saved="2026-11-15T12:00:00Z")
    save("old", tmp_path / "old", "three", saved="2026-11-01T12:00:00Z")
    save("done", tmp_path / "done", saved="2026-11-18T12:00:00Z")

    def names(**filters):
        return [r["repository"] for r in open_work.open_work(store, CLI_ENV, now=NOW, **filters)["repositories"]]
    assert names() == ["new", "mid", "old"] and left_out(store) == {"nothing_open": 1}
    assert names(since="7d") == ["new", "mid"] and left_out(store, since="7d") == {"nothing_open": 1, "before_since": 1}
    assert names(limit=1) == ["new"] and left_out(store, limit=1) == {"nothing_open": 1, "repositories": 2}
    assert names(repo="mid") == ["mid"] and left_out(store, repo="mid") == {}
    assert names(repo="mid", since="7d", limit=1) == ["mid"] and left_out(store, repo="mid", since="7d", limit=1) == {}
    assert names(repo="old", since="7d") == [] and left_out(store, repo="old", since="7d") == {"before_since": 1}
    assert lines(store, repo="mdi\x1b") == [r"No saved handoff found for --repo mdi\x1b."]
    assert lines(store, repo="mdi", since="7d", limit=1) == ["No saved handoff found for --repo mdi."]
    with pytest.raises(ValueError, match="--limit takes a number from 1"):
        names(limit=0)


def test_a_store_without_pointers_and_a_store_switched_off(store, tmp_path, save):
    assert lines(store) == [open_work.NONE_SAVED]
    assert not store.root.exists()
    save("one", tmp_path / "app", "go on")
    off = lines(store, {**CLI_ENV, "CLAUDNA_SESSION_STORE": "0"})
    assert off == [open_work.SWITCHED_OFF, *lines(store)]
    shutil.rmtree(store.root / "continuity")  # a store from before the pointers
    assert lines(store) == [open_work.NONE_SAVED]


def test_the_command_reads_only_and_prints_text_or_json(store, tmp_path, save, monkeypatch, capsys):
    save("one", tmp_path / "app", "go on")
    monkeypatch.delenv("BOT_ID", raising=False)

    def state():
        return {path: (path.lstat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
                for path in tmp_path.rglob("*")}
    before = state()
    assert main(["open", "--root", str(store.root)]) == 0
    assert "  next: go on" in capsys.readouterr().out.splitlines()
    assert main(["open", "--json", "--repo", "app", "--limit", "3", "--root", str(store.root)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [r["next_steps"] for r in data["repositories"]] == [[{"days": None, "text": "go on"}]]
    assert set(data) == {"repositories", "left_out", "notes"}
    assert main(["open", "--since", "soon", "--root", str(store.root)]) == 1
    assert "error: --since takes" in capsys.readouterr().err
    monkeypatch.setenv("BOT_ID", "robin")
    assert main(["open", "--root", str(store.root)]) == 0
    assert "Left out: 1 handoff by somebody else." in capsys.readouterr().out
    assert state() == before


def test_the_pages_name_the_limits_that_hold():
    depth = (ROOT / "skills/session/open.md").read_text(encoding="utf-8")
    assert (f"at most {open_work.NEXT_STEPS} next steps and {open_work.QUESTIONS} open questions, "
            f"each cut at {open_work.ITEM_LENGTH} characters") in depth
    assert f"more than {open_work.OLD_DAYS} days ago" in depth
    usage = (ROOT / "skills/session/help.md").read_text(encoding="utf-8")
    assert f"{open_work.REPOSITORIES} for `open`" in usage
