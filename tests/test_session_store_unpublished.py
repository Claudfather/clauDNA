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
import time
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
    return put(handle, name, json.dumps({"path": str(source), "sha256": digest or sha256(source),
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

ISSUE = "https://github.com/acme/shop/issues/7"


def unclear(place: str) -> str:
    return f"a record of it names {place} and does not clearly say that it went there"


@pytest.mark.parametrize("destination, place", [
    (ISSUE, "GitHub"),
    ("https://git.example.com/acme/shop/issues/7", "GitHub"),
    ("https://www.notion.so/acme/Page-1", "Notion"),
    ("documentation/planning/queue.md", "documentation/"),
    ("documentation/planning/", "documentation/"),
    ("{shop}/documentation/planning/queue.md", "documentation/"),
    ("vault", "the vault"),
    ("vault: /home/a/vault/_shared/queue.md", "the vault"),
    ("vault: /home/a/vault/documentation/queue.md", "the vault"),
])
@pytest.mark.parametrize("sid", ["one", "later"])
def test_a_receipt_takes_a_document_off_the_list(store, shop, session, destination, place, sid):
    document = put(session("one", shop), "failed-login.md", text("Why the login failed"))
    for name in ("queue.md", document.name):
        (shop / "documentation" / "planning").mkdir(parents=True, exist_ok=True)
        (shop / "documentation" / "planning" / name).write_text("a copy")
    receipt(session(sid, shop), document, destination.format(shop=shop))
    data = look(store, shop)
    assert data["documents"] == [] and data["elsewhere"] == {place: 1}
    assert left_out(store, shop) == {}


@pytest.mark.parametrize("word", [*unpublished.WENT_OUT, "Published"])
def test_these_words_say_that_it_went_out(store, shop, session, word):
    document = put(session("one", shop), "a.md", text())
    receipt(store.session("one"), document, "vault", status=word)
    assert look(store, shop)["elsewhere"] == {"the vault": 1}


@pytest.mark.parametrize("word", [
    "suggest_update", "suggest_supersede", "duplicate, existing note kept", "prepared", "planned", "draft", "skipped",
    "declined", "aborted", "timed out", "queued", "in progress", "denied", "waiting for a yes", "incomplete",
    "nothing written", "already exists", "conflict", "403", "formatted", "failed", "unknown", "created", "completed",
    "not published", "published in part", "", None])
def test_every_other_word_reads_cannot_tell(store, shop, session, word):
    document = put(session("one", shop), "a.md", text())
    receipt(store.session("one"), document, "vault", status=word)
    assert reason(store, shop) == unclear("the vault")


@pytest.mark.parametrize("lines, place", [
    ("| {path} | {digest} | " + ISSUE + " | published |", "GitHub"),
    ("Title: Why it failed\nSource: {path}\nSHA-256: {digest}\nWhere: vault\nStatus: published", "the vault"),
    ("- Source: `{path}`\n- SHA-256: `{digest}`\n\n- Result: **published**, " + ISSUE, None),
    ("- Source: `{path}`\n- SHA-256: `{digest}`\n\n- Result: " + ISSUE + "\n- Status: **published**.", None),
    ("- Source: `{path}`\n- SHA-256: `{digest}`\n- Result: " + ISSUE + "\n- Status: **published**.", "GitHub"),
    ("- **Source:** `{path}`\n- **SHA-256:** `{digest}`\n- **Where:** vault\n- **Status:** published", "the vault"),
    ("Plan: {path}\nSHA-256: {digest}\n\n| Slice | Issue | Status |\n|---|---|---|\n"
     "| 1 | " + ISSUE + " | published |", None),
    ("Plan: {path}\nSHA-256: {digest}\n| 1 | " + ISSUE + " | published |", None),
    ("Plan: {path}\nSHA-256: {digest}\n\nSlice: 1\nIssue: " + ISSUE + "\nStatus: published", None),
    ("| {path} | {digest} | " + ISSUE + " | published | the check failed |", None),
    ("| {path} | {digest} | " + ISSUE + " |", None),
    ("| {path} | {digest} | here | published |\n| {path} | {digest} | vault | waiting |", None),
    ("| {path} | {digest} | " + ISSUE + " | published |\n| {path} | {digest} | vault | waiting |", "GitHub"),
    ("| {digest} | " + ISSUE + " | published |", None),
    ("Saved `{path}`, SHA-256 {digest}, published in the vault", None),
    ("## Receipt\nSource: {path}\nSHA-256: {digest}\nWhere: " + ISSUE + "\nStatus: published\n\nOne plan.",
     "GitHub"),
    ("receipts:\n  - source: {path}\n    sha256: {digest}\n    where: " + ISSUE + "\n    status: published", "GitHub"),
    ("```json\n{{\n  \"path\": \"{path}\",\n  \"sha256\": \"{digest}\",\n  \"url\": \"" + ISSUE + "\",\n"
     "  \"status\": \"published\"\n}}\n```", "GitHub"),
    ("The check failed.\n\nSource: {path}\nSHA-256: {digest}\nWhere: " + ISSUE + "\nStatus: published", None),
    ("Source: {path}\nSHA-256: {digest}\nWhere: " + ISSUE + "\nStatus: published\nChecks:\n  keys: failed", None),
])
def test_a_receipt_in_plain_text(store, shop, session, lines, place):
    document = put(session("one", shop), "documentation/v1.2 of the vault, not failed.md", text("Why it failed"))
    put(store.session("one"), "receipt.md", lines.format(path=document, digest=sha256(document)))
    data = look(store, shop)
    assert data["elsewhere"] == ({place: 1} if place else {})
    assert place or data["documents"][0]["cannot_tell"] == unclear("the vault" if "vault" in lines else "GitHub")


@pytest.mark.parametrize("below", [
    "slices:\n  - slice: 1\n    where: {issue}\n    status: published",
    "slices:\n- slice: 1\n  where: {issue}\n  status: published",
    "review:\n  where: {issue}\n  status: posted",
    "review:\n\twhere: {issue}\n\tstatus: posted",
    "result:\n  where: {issue}\n  status: published",
    "## Slice 1\nwhere: {issue}\nstatus: published",
    "## Slice: 1\nwhere: {issue}\nstatus: published",
    "**Slice 1**\nwhere: {issue}\nstatus: published",
    "**Slice 1: the queue**\nwhere: {issue}\nstatus: published",
    "Slice 1:\nwhere: {issue}\nstatus: published",
    "Slice 1: \nwhere: {issue}\nstatus: published",
    "Slice 1\n-------\nwhere: {issue}\nstatus: published",
    "\nresult: {issue}\nstatus: published",
    "{{\"slice\": 1, \"where\": \"{issue}\", \"status\": \"published\"}}",
])
@pytest.mark.parametrize("above", ["plan: {path}\nsha256: {digest}\n", "- plan: {path}\n  sha256: {digest}\n",
                                   "- plan: {path}\n- sha256: {digest}\n"])
def test_what_stands_in_another_entry_is_not_said_of_the_document(store, shop, session, above, below):
    document = put(session("one", shop), "a.md", text())
    put(store.session("one"), "record.yaml", (above + below).format(
        path=document, digest=sha256(document), issue=ISSUE))
    assert reason(store, shop) == unclear("GitHub")


@pytest.mark.parametrize("lines, gone", [
    ("plan: {path}\nsha256: {digest}\n  where: {issue}\n  status: published", False),
    ("plan: {path}\nsha256: {digest}\n- where: {issue}\n- status: published", False),
    ("- plan: {path}\n  sha256: {digest}\n- slice: 1\n  where: {issue}\n  status: published", False),
    ("- plan: {path}\n- sha256: {digest}\n- slice: 1\n  where: {issue}\n  status: published", False),
    ("- plan: {path}\n  sha256: {digest}\n  where: {issue}\n  status: published", True),
    ("- plan: {path}\n- sha256: {digest}\n- where: {issue}\n- status: published", True),
])
def test_an_item_with_more_lines_is_an_entry_and_so_is_a_list_of_short_ones(store, shop, session, lines, gone):
    document = put(session("one", shop), "a.md", text())
    put(store.session("one"), "record.yaml", lines.format(path=document, digest=sha256(document), issue=ISSUE))
    data = look(store, shop)
    assert data["elsewhere"] == ({"GitHub": 1} if gone else {})
    assert gone or data["documents"][0]["cannot_tell"] == unclear("GitHub")


@pytest.mark.parametrize("record, place", [
    ({"verdict": "accepted", "findings": [{"text": "Say it in documentation/guides/EXPORT.md, published last week"}]},
     "documentation/"),
    ({"verdict": "accepted", "findings": [{"text": f"The same as {ISSUE}", "state": "published"}]}, "GitHub"),
    ({"verdict": "accepted", "findings": [{"text": "the vault has a note"}]}, "the vault"),
    ({"slices": [{"slice": 1, "pr": "https://github.com/acme/shop/pull/12", "status": "published"}]}, "GitHub"),
    ({"slices": [{"slice": 1, "issue": ISSUE, "status": "published"}]}, "GitHub"),
    ({"slice": {"number": 1, "issue": ISSUE, "status": "published"}}, "GitHub"),
    ({"findings": [{"text": "Say it", "issue": ISSUE, "status": "posted"}]}, "GitHub"),
    ({"review": {"issue": ISSUE, "status": "posted"}}, "GitHub"),
    ({"result": {"issue": ISSUE, "status": "published"}}, "GitHub"),
    ({"result": f"{ISSUE}#issuecomment-1", "status": "posted"}, "GitHub"),
    ({"status": "published", "links": [ISSUE]}, "GitHub"),
    ({"destination": "vault", "status": "published", "dry_run": True}, "the vault"),
    ({"destination": "github-pr", "status": "published", "result": "https://github.com/acme/shop/pull/12"}, "GitHub"),
    ({"destination": "artifacts", "status": "published", "links": [ISSUE]}, "GitHub"),
    ({"results": [{"to": "here", "status": "published"}, {"to": "vault", "status": "waiting"}]}, "the vault"),
    ({"verdict": "accepted", "findings": []}, None),
    ({"slices": [{"slice": 1, "branch": "feat/queue", "status": "done"}], "repository": "https://github.com/acme/shop"},
     None),
    ({"destination": "private artifact area", "status": "published"}, None),
    ({"destination": "artifacts", "status": "published"}, None),
])
def test_a_record_that_is_no_receipt_of_an_export(store, shop, session, record, place):
    document = put(session("one", shop), "a.md", text())
    put(store.session("one"), "record.json", json.dumps({"plan": str(document), "plan_sha256": sha256(document),
                                                         **record}))
    assert reason(store, shop) == (unclear(place) if place else None)
    assert left_out(store, shop) == {}


SOURCES = [{"path": "{a}", "sha256": "{A}"}, {"path": "{b}", "sha256": "{B}"}]
WENT, KEPT = {"url": ISSUE, "status": "published"}, {"url": ISSUE, "status": "already there"}


@pytest.mark.parametrize("record, gone", [
    ([{**SOURCES[0], **WENT}, {**SOURCES[1], **KEPT}], ["a"]),
    ({"receipts": [{**SOURCES[0], **WENT}, {**SOURCES[1], **KEPT}]}, ["a"]),
    ([{**SOURCES[0], **WENT}, {**SOURCES[1], **WENT, "error": "no answer"}], ["a"]),
    ({"receipts": [{**SOURCES[0], **WENT}, {**SOURCES[1], **WENT}], "error": "no answer"}, []),
    ({"results": [{"source": SOURCES[0], "result": WENT}, {"source": SOURCES[1], "result": KEPT}]}, []),
    ({"{a}": {"sha256": "{A}", **WENT}, "{b}": {"sha256": "{B}", **KEPT}}, []),
    ("| Source | SHA-256 | Where | Status |\n|---|---|---|---|\n"
     f"| {{a}} | {{A}} | {ISSUE} | published |\n| {{b}} | {{B}} | {ISSUE} | already there |\n", ["a"]),
    ("\n".join(json.dumps(one) for one in ({**SOURCES[0], **WENT}, {**SOURCES[1], **KEPT})), ["a"]),
    ("Source: {a}\nSHA-256: {A}\nWhere: vault\nStatus: published\n\n"
     "Source: {b}\nSHA-256: {B}\nWhere: vault\nStatus: already there\n", ["a"]),
    ({"sources": SOURCES, "destination": ISSUE, "status": "published"}, []),
    ({"sources": SOURCES, "destination": {"kind": "issue", "url": ISSUE}, "status": "published"}, []),
    ({"sources": SOURCES, "destination": ISSUE, "status": "published", "errors": [{"file": "b.md"}]}, []),
    ({"sources": SOURCES, "review": {"url": ISSUE, "status": "posted"}}, []),
    ({"failed": SOURCES, "destination": ISSUE, "status": "published"}, []),
    ({"plan": "{a}", "plan_sha256": "{A}", "review": "{b}", "review_sha256": "{B}", **WENT}, []),
    ("\n".join(json.dumps(one) for one in (*SOURCES, {"slice": 1, **WENT})), []),
    ("Source: {a}\nSHA-256: {A}\n\nResult: " + ISSUE + "\nStatus: published\n\n"
     "Source: {b}\nSHA-256: {B}\n\nResult: waiting\n", []),
    ({"sources": SOURCES, "results": [WENT, KEPT]}, []),
])
def test_in_a_record_of_two_documents_each_has_its_own_result(store, shop, session, record, gone):
    one = session("one", shop)
    paths = {name: put(one, f"{name}.md", text(name)) for name in ("a", "b")}
    content = record if isinstance(record, str) else json.dumps(record)
    for name, path in paths.items():
        content = content.replace(f"{{{name}}}", str(path)).replace(f"{{{name.upper()}}}", sha256(path))
    put(one, "receipt.txt", content)
    entries = look(store, shop)["documents"]
    assert sorted(entry["title"] for entry in entries) == [name for name in ("a", "b") if name not in gone]
    assert all(entry["cannot_tell"] for entry in entries)


@pytest.mark.parametrize("where", ["https://tracker.example.com/42", "/srv/notes/queue.md", "the wiki"])
def test_a_receipt_for_a_place_that_is_not_known_reads_cannot_tell(store, shop, session, where):
    receipt(session("one", shop), put(store.session("one"), "a.md", text()), where)
    assert reason(store, shop) == "a record says that it went out and names no place that this list knows"


def test_what_changed_in_the_copy_is_no_result(store, shop, session):
    document = put(session("one", shop), "a.md", text())
    put(store.session("one"), "receipt.json", json.dumps({
        "path": str(document), "sha256": sha256(document), "url": ISSUE, "status": "published",
        "changes": [{"line": 3, "was": "a"}, {"line": 9, "was": "b"}]}))
    assert look(store, shop)["elsewhere"] == {"GitHub": 1}


def test_a_document_that_went_out_with_a_picture(store, shop, session):
    document = put(session("one", shop), "a.md", text())
    put(store.session("one"), "receipt.json", json.dumps({
        "receipts": [{"path": str(document), "sha256": sha256(document), **WENT},
                     {"path": "queue.png", "sha256": "0" * 64, **WENT}]}))
    assert look(store, shop)["elsewhere"] == {"GitHub": 1}


def test_another_file_with_the_same_text_went_out_too(store, shop, session):
    first, second = (put(session(sid, shop), f"{sid}.md", text()) for sid in ("one", "two"))
    receipt(store.session("one"), first, ISSUE)
    assert look(store, shop)["elsewhere"] == {"GitHub": 2}
    second.write_text(text("changed"))
    assert titles(store, shop) == ["changed"] and reason(store, shop) is None


def test_an_older_text_that_went_out_reads_cannot_tell(store, shop, session):
    document = put(session("one", shop), "a.md", text())
    receipt(store.session("one"), document, ISSUE, digest="0" * 64)
    words = "what went to GitHub is not the text it has now"
    assert reason(store, shop) == words
    assert unpublished.render(look(store, shop))[2].endswith(f"Move the export to a queue (cannot tell: {words})")
    receipt(store.session("one"), document, ISSUE, status="failed", name="receipt-2.json")
    assert reason(store, shop) == words


def test_a_copy_in_documentation_counts_while_it_is_there(store, shop, session):
    document = put(session("one", shop), "a.md", text())
    receipt(store.session("one"), document, "documentation/planning/a.md")
    assert reason(store, shop) == "it went to documentation/, and the file is not there now"
    (shop / "documentation" / "planning").mkdir(parents=True)
    (shop / "documentation" / "planning" / "a.md").write_text("a copy")
    assert look(store, shop)["elsewhere"] == {"documentation/": 1}
    assert look(store, shop / "documentation")["elsewhere"] == {"documentation/": 1}


def test_a_clear_receipt_counts_beside_a_failed_one(store, shop, session):
    document = put(session("one", shop), "a.md", text())
    receipt(store.session("one"), document, ISSUE, status="failed")
    receipt(store.session("one"), document, ISSUE, name="receipt-2.json")
    assert look(store, shop)["elsewhere"] == {"GitHub": 1}


def test_a_document_that_names_another_is_no_record(store, shop, session):
    document = put(session("one", shop), "a.md", text("a"))
    put(store.session("one"), "b.md", text("b") + f"\nSource: {document}\nSHA-256: {sha256(document)}\n"
                                                  f"Where: {ISSUE}\nStatus: published\n")
    put(store.session("one"), "ledger.json", json.dumps({"plan": str(document), "issue": ISSUE}))
    assert sorted(titles(store, shop)) == ["a", "b"]
    assert {entry["cannot_tell"] for entry in look(store, shop)["documents"]} == {None}


@pytest.mark.parametrize("long", ["x", "/", "x ", "documentation", "https://a", "|", "[", "{"])
def test_a_long_record_is_read_quickly(store, shop, session, long):
    document = put(session("one", shop), "a.md", text())
    filler = (long * 100_000)[:100_000]
    put(store.session("one"), "receipt.txt", f"{filler}\n\nSource: {document}\nSHA-256: {sha256(document)}\n"
                                             f"Where: {ISSUE}\nStatus: published\n")
    begun = time.monotonic()
    assert look(store, shop)["elsewhere"] == {"GitHub": 1}
    assert time.monotonic() - begun < 5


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
    put(one, "receipt-1.json", json.dumps({"source": {"path": str(document), "sha256": sha256(document)},
                                           "result": {"destination": "artifacts", "status": "published"}}))
    assert reason(store, shop) is None
    for where in ("artifacts", str(document.parent), str(document)):
        receipt(one, document, where)
        assert reason(store, shop) is None


@pytest.mark.parametrize("where", ["artifacts", "{area}", "{area}/", "{file}", "artifacts: {area}",
                                   "~/.claudna/sessions/one/artifacts/"])
def test_a_receipt_for_the_private_area_that_names_an_issue_too(store, shop, session, where):
    one = session("one", shop)
    document = put(one, "a.md", text())
    where = where.format(area=one.paths.artifacts, file=document)
    put(one, "receipt-1.json", json.dumps({"path": str(document), "sha256": sha256(document), "status": "published",
                                           "destination": where, "issue": ISSUE}))
    assert reason(store, shop) == unclear("GitHub")


@pytest.mark.parametrize("also", [{}, {"copy": "{scratch}/a.md"}])
def test_a_place_may_have_the_private_areas_name_in_it(store, shop, session, also):
    one = session("one", shop)
    document = put(one, "artifacts.md", text())
    also = {name: value.format(scratch=one.paths.scratch) for name, value in also.items()}
    put(one, "receipt-1.json", json.dumps({"path": str(document), "sha256": sha256(document), "status": "published",
                                           "url": "https://github.com/acme/artifacts/issues/7", **also}))
    assert look(store, shop)["elsewhere"] == {"GitHub": 1}


def test_a_receipt_for_the_private_area_does_not_hide_the_one_beside_it(store, shop, session):
    document = put(session("one", shop), "a.md", text())
    entry = {"path": str(document), "sha256": sha256(document), "status": "published"}
    put(store.session("one"), "receipts.json", json.dumps([{**entry, "destination": "artifacts"},
                                                           {**entry, "destination": ISSUE}]))
    assert look(store, shop)["elsewhere"] == {"GitHub": 1}


def test_the_same_bytes_on_a_remote_branch_take_it_off_the_list(store, shop, session):
    one = session("one", shop)
    pushed, local = put(one, "a.md", text("pushed")), put(one, "b.md", text("committed only"))
    for name, source in (("a.md", pushed), ("b.md", local)):
        (shop / name).write_bytes(source.read_bytes())
        git(shop, "add", name)
        git(shop, "commit", "-qm", name)
        if name == "a.md":
            git(shop, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(shop, "remote", "add", "origin", "git@github.com:acme/shop.git")
    data = look(store, shop)
    assert [entry["title"] for entry in data["documents"]] == ["committed only"]
    assert data["elsewhere"] == {"a remote branch": 1}
    for address, gone in (("/srv/git/shop.git", 0), ("../shop.git", 0), ("file:///srv/git/shop.git", 0),
                          ("https://github.com/acme/shop", 1), ("ssh://git@github.com/acme/shop", 1)):
        git(shop, "remote", "set-url", "origin", address)
        assert look(store, shop)["elsewhere"].get("a remote branch", 0) == gone, address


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
