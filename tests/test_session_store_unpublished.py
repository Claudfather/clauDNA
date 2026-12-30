"""``unpublished`` (unpublished.py): this project's documents without a record that they left this computer.

Every store, folder, repository and document here is made up. Sessions open
through the SessionStart hook, as they do on Claude Code. The repositories are
real ones without a network: a remote branch is a ref that the test writes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from conftest import CLI_ENV

from claudna.session_store import boundaries, unpublished
from claudna.session_store.cli import main

pytestmark = pytest.mark.usefixtures("quiet_hooks")

ROOT = Path(__file__).resolve().parents[1]
ROBIN = {**CLI_ENV, "BOT_ID": "robin", "BOT_NAME": "robin", "FLEET_NAME": "garden"}
WREN = {**CLI_ENV, "BOT_ID": "wren", "BOT_NAME": "wren", "FLEET_NAME": "garden"}
GIT_ENV = {"PATH": os.environ["PATH"], "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.invalid",
           "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.invalid"}


def git(folder: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(folder), *args], env=GIT_ENV, capture_output=True, text=True,
                          check=True, timeout=20).stdout.strip()


@pytest.fixture
def shop(tmp_path) -> Path:
    folder = tmp_path / "web-shop"
    folder.mkdir()
    git(folder, "init", "-q", "-b", "main")
    return folder


@pytest.fixture
def session(store):
    """Open a session in ``folder``."""
    def run(sid, folder, env=CLI_ENV, host="claude"):
        folder.mkdir(parents=True, exist_ok=True)
        boundaries.handle("SessionStart", {"session_id": sid, "transcript_path": str(folder / f"{sid}.jsonl"),
                                           "cwd": str(folder), "source": "startup"},
                          store=store, env=env, host=boundaries.HOSTS[host])
        return store.session(sid)
    return run


def text(title="Move the export to a queue", kind="plan", created="2026-12-28", extra="") -> str:
    return f'---\ntitle: "{title}"\ntype: {kind}\nstatus: draft\nowner: a\ncreated: {created}\n{extra}---\n\n# {title}\n'


def put(handle, name: str, content: str | bytes) -> Path:
    path = handle.paths.artifacts / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    return path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def receipt(handle, source: Path, destination: str, status="published", name="receipt-1.json", digest=None) -> Path:
    return put(handle, name, json.dumps({"sources": [{"path": str(source), "sha256": digest or sha256(source)}],
                                         "destination": destination, "status": status}))


def look(store, folder, env=CLI_ENV) -> dict:
    return unpublished.unpublished(store, env, folder=folder)


def titles(store, folder, env=CLI_ENV) -> list[str]:
    return [entry["title"] for entry in look(store, folder, env)["documents"]]


def left_out(store, folder, env=CLI_ENV) -> dict:
    return {reason: number for reason, number in look(store, folder, env)["left_out"].items() if number}


def reason(store, folder) -> str | None:
    return look(store, folder)["documents"][0]["cannot_tell"]


def test_the_list_names_kind_date_and_title_newest_first(store, shop, session):
    one = session("one", shop)
    put(one, "queue/00_QUEUE.md", text())
    for number in range(1, 5):
        put(one, f"queue/0{number}_step.md", text(f"Step {number}"))
    put(one, "investigations/login_2026-12-21_note.md", text("Login fails after midnight", "knowledge", "2026-12-21"))
    put(one, "security/00_REPORT.md", text("Security audit", "audit", "2026-12-20"))
    put(one, "choice.md", text("Which queue", "decision", "2026-12-19"))
    put(one, "review.md", text("Review of the export", "review", "2026-12-18"))
    one.paths.handoff.write_text("a handoff\n")

    data = look(store, shop)
    assert unpublished.render(data) == [
        "Documents of this project with no record that they left this computer, newest first:",
        "",
        " 1  plan           2026-12-28  Move the export to a queue (and 4 parts)",
        " 2  investigation  2026-12-21  Login fails after midnight",
        " 3  audit          2026-12-20  Security audit",
        " 4  decision       2026-12-19  Which queue",
        " 5  review         2026-12-18  Review of the export",
        "",
        "Not shown: 1 handoff.",
        unpublished.KNOWN,
    ]
    first, _, audit = data["documents"][:3]
    assert first["path"] == str(one.paths.artifacts / "queue" / "00_QUEUE.md") and first["session"] == "one"
    assert [Path(part["path"]).name for part in first["parts"]] == [f"0{n}_step.md" for n in range(1, 5)]
    assert first["folder"] == str(shop) and not first["security"] and audit["security"]


def test_an_empty_list_says_so(store, shop, session):
    assert unpublished.render(look(store, shop)) == [unpublished.NONE, unpublished.KNOWN]
    receipt(session("one", shop), put(session("two", shop), "a.md", text()), "https://github.com/acme/shop/issues/7")
    assert unpublished.render(look(store, shop)) == [
        unpublished.NONE, "", "Not shown: 1 that went elsewhere (1 GitHub).", unpublished.KNOWN]


def test_twenty_rows_and_a_count_of_the_older_ones(store, shop, session):
    one = session("one", shop)
    for day in range(1, 24):
        put(one, f"{day}.md", text(f"plan {day}", created=f"2026-12-{day:02}"))
    assert titles(store, shop) == [f"plan {day}" for day in range(23, 3, -1)]
    assert left_out(store, shop) == {"older": 3}


# Whose, and which project.

def test_only_this_project_with_its_worktrees_subfolders_and_links(store, tmp_path, shop, session):
    (shop / "a").write_text("a")
    git(shop, "add", "a")
    git(shop, "commit", "-qm", "a")
    git(shop, "worktree", "add", "-q", str(tmp_path / "shop-fix"))
    for sid, folder in (("root", shop), ("tree", tmp_path / "shop-fix"), ("deep", shop / "api" / "src")):
        put(session(sid, folder), "a.md", text(f"from {sid}"))
    put(session("other", tmp_path / "notes-api"), "a.md", text("another project"))
    (tmp_path / "link").symlink_to(shop)
    for here in (shop, tmp_path / "shop-fix", shop / "api", tmp_path / "link"):
        assert sorted(titles(store, here)) == ["from deep", "from root", "from tree"]
        assert left_out(store, here) == {}
    assert titles(store, tmp_path / "notes-api") == ["another project"]


def test_a_folder_that_is_gone_is_counted(store, tmp_path, shop, session):
    put(session("gone", tmp_path / "shop-fix"), "a.md", text())
    shutil.rmtree(tmp_path / "shop-fix")
    assert titles(store, shop) == [] and left_out(store, shop) == {"folder_gone": 1}


def test_a_private_session_leaves_no_trace(store, tmp_path, shop, session):
    secret = session("secret", shop)
    document = put(secret, "a.md", text("private"))
    put(session("open", shop), "b.md", document.read_bytes())
    receipt(secret, document, "https://github.com/acme/shop/issues/7")
    secret.paths.handoff.write_text("a handoff\n")
    away = session("away", tmp_path / "gone")
    put(away, "a.md", text("private too"))
    shutil.rmtree(tmp_path / "gone")
    for handle in (secret, away):
        handle.set_private(True)
    assert [entry["session"] for entry in look(store, shop)["documents"]] == ["open"]
    assert left_out(store, shop) == {}


def test_a_person_sees_those_of_people_and_a_bot_its_own(store, shop, session):
    put(session("person", shop), "a.md", text("a person's"))
    put(session("robin", shop, ROBIN), "a.md", text("robin's"))
    put(session("wren", shop, WREN), "a.md", text("wren's"))
    session("wren", shop, WREN).paths.handoff.write_text("a handoff\n")
    assert titles(store, shop) == ["a person's"] and left_out(store, shop) == {"bots": 2}
    assert titles(store, shop, ROBIN) == ["robin's"] and left_out(store, shop, ROBIN) == {"others": 2}


def test_a_session_whose_log_is_damaged_is_counted_not_shown(store, shop, session):
    one = session("one", shop)
    put(one, "a.md", text())
    with one.paths.lifecycle.open("a") as log:
        log.write("{ broken\n")
    assert titles(store, shop) == [] and left_out(store, shop) == {"unproven": 1}


# What is a document.

def test_other_files_are_counted_by_kind_and_none_is_skipped_in_silence(store, shop, session):
    one = session("one", shop)
    put(one, "good.md", text("good"))
    put(one, "runbook.md", text("a runbook", "runbook"))
    put(one, "plain.md", "# no header\n")
    put(one, "unclosed.md", "---\ntitle: a\ntype: plan\n")
    put(one, "bytes.md", b"---\ntitle: \xff\xfe\ntype: plan\n---\n")
    put(one, "picture.png", b"\x89PNG")
    (one.paths.artifacts / "link.md").symlink_to(shop / "elsewhere.md")
    assert titles(store, shop) == ["good"]
    assert left_out(store, shop) == {"other_kinds": 1, "no_header": 1, "unreadable": 3}
    assert "Not shown: 1 of another kind, 1 without a header, 3 that could not be read." in unpublished.render(
        look(store, shop))


def test_a_title_is_written_out_and_cut_and_a_missing_one_is_the_file_name(store, shop, session):
    one = session("one", shop)
    put(one, "a.md", text("safe\u202eevil\x1b[2J", created="2026-12-28"))
    put(one, "b.md", text("x" * 300, created="2026-12-27"))
    put(one, "c.md", "---\ntype: plan\ncreated: 2026-12-26\n---\n")
    put(one, "d.md", "---\ntitle: 'It''s here' # note\ntype: plan # note\ncreated: \"2026-12-25\"\n---\n")
    assert titles(store, shop) == ["safe\\u202eevil\\x1b[2J", "x" * (unpublished.TITLE_LENGTH - 1) + "…", "c",
                                   "It's here"]


def test_the_date_is_the_newest_the_header_names_or_the_files_own(store, shop, session):
    one = session("one", shop)
    put(one, "a.md", text("a", created="2026-12-01", extra="updated: 2026-12-09\n"))
    path = put(one, "b.md", "---\ntitle: b\ntype: plan\ncreated: soon\n---\n")
    moment = datetime(2026, 12, 5, 12, tzinfo=timezone.utc).timestamp()
    os.utime(path, (moment, moment))
    assert [(entry["title"], entry["date"]) for entry in look(store, shop)["documents"]] == [
        ("a", "2026-12-09"), ("b", "2026-12-05")]


# What went elsewhere.

@pytest.mark.parametrize("destination, place", [
    ("https://github.com/acme/shop/issues/7", "GitHub"),
    ("https://git.example.com/acme/shop/pull/7", "GitHub"),
    ("https://www.notion.so/acme/Page-1", "Notion"),
    ("/home/a/web-shop/documentation/planning/queue.md", "documentation/"),
    ("vault: /home/a/vault/_shared/queue.md", "the vault"),
])
@pytest.mark.parametrize("sid", ["one", "later"])
def test_a_record_of_an_export_takes_a_document_off_the_list(store, shop, session, destination, place, sid):
    document = put(session("one", shop), "failed-login.md", text())
    receipt(session(sid, shop), document, destination)
    data = look(store, shop)
    assert data["documents"] == [] and data["elsewhere"] == {place: 1}
    assert left_out(store, shop) == {}


@pytest.mark.parametrize("line, place", [
    ("| {path} | {digest} | documentation/planning/queue/plan.md | written |", "documentation/"),
    ("{path} ({digest}) -> https://github.com/acme/shop/issues/7", "GitHub"),
    ("Saved `{path}`, SHA-256 {digest}, in the vault", "the vault"),
    ("| {path} | {digest} | documentation/planning/queue/plan.md | failed |", None),
    ("{path} {digest}", None),
    ("{other} {digest} documentation/planning/queue/plan.md", None),
])
def test_a_record_with_everything_in_one_line(store, shop, session, line, place):
    document = put(session("one", shop), "documentation/v1.2 of the vault, not failed.md", text())
    put(store.session("one"), "receipt.md", line.format(path=document, digest=sha256(document),
                                                        other=document.with_name("vault notes")))
    assert look(store, shop)["elsewhere"] == ({place: 1} if place else {})


def test_a_record_in_words_counts_as_well(store, shop, session):
    document = put(session("one", shop), "a.md", text())
    put(store.session("one"), "receipt.md", f"Source: {document}\nSHA-256: {sha256(document)}\n"
                                            f"Result: https://github.com/acme/shop/issues/7\n")
    assert look(store, shop)["elsewhere"] == {"GitHub": 1} and left_out(store, shop) == {}


@pytest.mark.parametrize("change, words", [
    ({"digest": "0" * 64}, "what went to GitHub is not the text it has now"),
    ({"status": "failed"}, "its last export left no clear record"),
    ({"status": "unknown"}, "its last export left no clear record"),
    ({"destination": "somewhere"}, "its last export left no clear record"),
])
def test_a_record_that_proves_nothing_reads_cannot_tell(store, shop, session, change, words):
    document = put(session("one", shop), "a.md", text())
    receipt(store.session("one"), document, **{"destination": "https://github.com/acme/shop/issues/7", **change})
    assert reason(store, shop) == words
    assert unpublished.render(look(store, shop))[2].endswith(f"Move the export to a queue (cannot tell: {words})")


def test_a_clear_record_counts_beside_a_failed_one(store, shop, session):
    document = put(session("one", shop), "a.md", text())
    receipt(store.session("one"), document, "https://github.com/acme/shop/issues/7", status="failed")
    receipt(store.session("one"), document, "https://github.com/acme/shop/issues/8", name="receipt-2.json")
    assert look(store, shop)["elsewhere"] == {"GitHub": 1}


def test_a_document_that_names_another_is_no_record(store, shop, session):
    document = put(session("one", shop), "a.md", text("a"))
    put(store.session("one"), "b.md", text("b") + f"\nSee {document}, {sha256(document)}, "
                                                  "https://github.com/acme/shop/issues/7\n")
    put(store.session("one"), "ledger.json", json.dumps({"plan": str(document)}))
    assert sorted(titles(store, shop)) == ["a", "b"]
    assert {entry["cannot_tell"] for entry in look(store, shop)["documents"]} == {None}


@pytest.mark.parametrize("before, words", [
    (False, "publish ran in its session and left no record of it"), (True, None)])
def test_publish_without_a_record_reads_cannot_tell_when_it_ran_after_the_file(store, shop, session, before, words):
    one = session("one", shop)
    document = put(one, "a.md", text())
    moment = document.stat().st_mtime + (60 if before else -60)
    os.utime(document, (moment, moment))
    boundaries.handle("PostToolUse", {"session_id": "one", "cwd": str(shop), "tool_name": "Skill",
                                      "tool_input": {"skill": "claudna:publish", "args": "a.md"},
                                      "tool_response": {"success": True}},
                      store=store, env=CLI_ENV, host=boundaries.HOSTS["claude"])
    assert reason(store, shop) == words


def test_the_same_bytes_on_a_remote_branch_take_it_off_the_list(store, shop, session):
    one = session("one", shop)
    pushed, local = put(one, "a.md", text("pushed")), put(one, "b.md", text("committed only"))
    for name, source in (("a.md", pushed), ("b.md", local)):
        (shop / name).write_bytes(source.read_bytes())
        git(shop, "add", name)
        git(shop, "commit", "-qm", name)
        if name == "a.md":
            git(shop, "update-ref", "refs/remotes/origin/main", "HEAD")
    data = look(store, shop)
    assert [entry["title"] for entry in data["documents"]] == ["committed only"]
    assert data["elsewhere"] == {"a remote branch": 1}


def test_when_git_cannot_be_asked_the_last_line_says_so(store, shop, session, monkeypatch):
    put(session("one", shop), "a.md", text())
    monkeypatch.setenv("PATH", "/nonexistent")
    lines = unpublished.render(look(store, shop))
    assert lines[-1] == unpublished.KNOWN_WITHOUT_GIT and lines[2].endswith("Move the export to a queue")


def test_a_plan_leaves_the_list_part_by_part(store, shop, session):
    one = session("one", shop)
    files = [put(one, f"queue/0{number}_x.md", text(f"part {number}")) for number in range(3)]
    receipt(one, files[1], "https://github.com/acme/shop/issues/1", name="r1.json")
    entry = look(store, shop)["documents"][0]
    assert entry["title"] == "part 0" and [part["title"] for part in entry["parts"]] == ["part 2"]
    assert unpublished.render(look(store, shop))[2].endswith("part 0 (and 1 part)")
    receipt(one, files[0], "https://github.com/acme/shop/issues/2", name="r0.json")
    entry = look(store, shop)["documents"][0]
    assert entry["path"] is None and unpublished.render(look(store, shop))[2].endswith("part 0 (1 of its parts)")
    receipt(one, files[2], "https://github.com/acme/shop/issues/3", name="r2.json")
    assert look(store, shop)["documents"] == [] and look(store, shop)["elsewhere"] == {"GitHub": 1}


# The command.

def test_the_command_reads_only_and_prints_the_lines_also_as_json(store, shop, session, monkeypatch, capsys):
    one = session("one", shop)
    put(one, "a.md", text("Größe"))
    receipt(one, put(one, "b.md", text("b")), "https://github.com/acme/shop/issues/7")

    def state():
        return {str(path): (path.lstat().st_mtime_ns, path.is_file() and path.read_bytes())
                for top in (store.root, shop) for path in sorted(top.rglob("*"))}
    before = state()
    monkeypatch.chdir(shop)
    for name in ("BOT_ID", "BOT_NAME", "FLEET_NAME"):
        monkeypatch.delenv(name, raising=False)
    assert main(["unpublished", "--root", str(store.root)]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert main(["unpublished", "--root", str(store.root), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["lines"] == printed and any("Größe" in line for line in printed)
    assert data["documents"][0]["number"] == 1
    assert state() == before


def test_the_page_holds_to_what_the_reader_does():
    page = (ROOT / "skills" / "session" / "unpublished.md").read_text()
    skill = (ROOT / "skills" / "session" / "SKILL.md").read_text()
    assert f"at most {unpublished.ROWS} lines" in page
    for words in ("continuity artifact-path", "scripts/redact.py", "gh repo view", "--auto", "security audit",
                  "Nothing is committed. The original stays where it is.", "Left where it is."):
        assert words in page, words
    assert "`unpublished.md`" in skill and re.search(r"argument-hint: .*\bopen\|unpublished\b", skill)
    assert "| `unpublished` |" in (ROOT / "skills" / "session" / "help.md").read_text()
