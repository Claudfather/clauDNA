"""``open`` (open_work.py): what is still open in every folder with a saved handoff.

Every store, folder and handoff here is made up. Sessions open through the
SessionStart hook and save through ``handoff-write``, as they do on Claude Code,
so the pointers and the recorded openings are the store's own.
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from conftest import CLI_ENV, fire

from claudna.session_store import boundaries, continuity, open_work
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


@pytest.fixture
def save(store, monkeypatch, capsys):
    """Open a session in ``folder`` and save its handoff there."""
    def run(sid, folder, *steps, saved="2026-11-19T12:00:00Z", questions=(), env=CLI_ENV, host="claude"):
        folder.mkdir(parents=True, exist_ok=True)
        opened = {"session_id": sid, "transcript_path": str(folder / f"{sid}.jsonl"), "cwd": str(folder)}
        boundaries.handle("SessionStart", {**opened, "source": "startup"}, store=store, env=env,
                          host=boundaries.HOSTS[host])
        variable = {"claude": "CLAUDE_SESSION_ID", "codex": "CODEX_THREAD_ID"}[host]
        monkeypatch.setenv(variable, sid)
        monkeypatch.setattr(sys, "stdin", io.StringIO(document(folder, saved, steps, questions)))
        assert main(["handoff-write", "--session", sid, "--host", host, "--root", str(store.root), "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["publish"]["status"] == "published"
        monkeypatch.delenv(variable)
        return store.session(sid)
    return run


def lines(store, env=CLI_ENV, **filters) -> list[str]:
    return open_work.render(open_work.open_work(store, env, now=NOW, **filters))


def left_out(store, env=CLI_ENV, **filters) -> dict:
    left = open_work.open_work(store, env, now=NOW, **filters)["left_out"]
    return {reason: number for reason, number in left.items() if number}


def worktree(main_folder: Path, folder: Path) -> Path:
    """A linked worktree as Git lays one out, without running Git."""
    linked = main_folder / ".git" / "worktrees" / folder.name
    linked.mkdir(parents=True)
    (linked / "commondir").write_text("../..\n")
    folder.mkdir(parents=True)
    (folder / ".git").write_text(f"gitdir: {linked}\n")
    return folder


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


def test_a_handoff_from_codex_is_marked(store, tmp_path, save):
    save("one", tmp_path / "app", "go on", host="codex", env={})
    assert lines(store)[2:4] == [f"app  {tmp_path / 'app'}  Codex  saved 2026-11-19", "  next: go on"]


def test_worktrees_and_subfolders_count_as_their_repository(store, tmp_path, save):
    main_folder = tmp_path / "web-shop"
    (main_folder / ".git").mkdir(parents=True)
    save("main", main_folder, "from the main folder", saved="2026-11-17T12:00:00Z")
    save("sub", main_folder / "docs", "from a subfolder", saved="2026-11-16T12:00:00Z")
    tree = worktree(main_folder, tmp_path / "trees" / "coupons")
    save("tree", tree, "from the worktree", saved="2026-11-18T12:00:00Z")

    shown = lines(store)
    assert shown[2:4] == [f"web-shop  {tree}  saved 2026-11-18", "  next: from the worktree"]
    assert left_out(store) == {"older": 2}
    assert left_out(store, repo="web-shop") == {"older": 2}
    store.session("tree").set_private(True)
    assert lines(store)[2:4] == [f"web-shop  {main_folder}  saved 2026-11-17", "  next: from the main folder"]
    assert left_out(store) == {"older": 1}


def test_worktrees_of_a_bare_repository_belong_together(tmp_path):
    for name, expected in (("shop.git", "shop.git"), ("shop/.bare", "shop")):
        bare = tmp_path / name
        for number in ("one", "two"):
            linked = bare / "worktrees" / number
            linked.mkdir(parents=True)
            (linked / "commondir").write_text("../..\n")
            folder = tmp_path / f"{expected}-{number}"
            folder.mkdir()
            (folder / ".git").write_text(f"gitdir: {linked}\n")
        found = {open_work.repository(tmp_path / f"{expected}-{number}") for number in ("one", "two")}
        assert len(found) == 1 and found.pop()[1] == expected


def test_a_folder_that_is_gone_is_counted(store, tmp_path, save):
    save("one", tmp_path / "app", "go on")
    save("two", tmp_path / "old", "never again")
    shutil.rmtree(tmp_path / "old")
    shown = "\n".join(lines(store))
    assert "go on" in shown and "never again" not in shown
    assert left_out(store) == {"folder_gone": 1}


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
