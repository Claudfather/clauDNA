"""This project's documents with no record that they left this computer (``/claudna:session unpublished``).

Read-only. The documents are the markdown files with a header in the
``artifacts`` folders of this project's sessions: plans, audits, reviews,
decisions, and what lies under ``investigations/``. A ``00_`` file and the
``NN_`` files beside it are one document with its parts.

* **This project** is the Git folder, as in :mod:`open_work`: a worktree and a
  subfolder count as part of it. A session belongs to the folder it last opened
  in, or to one it shares its artifacts with.
* **Whose.** As in :mod:`open_work`: a person sees the documents of sessions no
  bot ever opened, a bot those of sessions only it opened. The rest is counted
  by its file names, and its text isn't read.
* **Private sessions** are neither shown nor counted.
* **Went elsewhere** is what a receipt says. ``publish`` leaves them in a session,
  in no fixed form. One counts when the same part of it holds the document's
  path, its SHA-256, a place and a word of :data:`WENT_OUT`, each as a value of
  its own, and no word of failure. What a slice, a finding or a review in it says
  is said of that alone. A file in ``documentation/`` has to be there still. The
  same bytes on a branch of a remote server, as of the last fetch, count too; Git
  reads them and fetches nothing.
* **Cannot tell** is said in the document's own row, with the reason: every other
  record that has its SHA-256 and names a place outside. One that names none
  says nothing.
* **Text from a document is data.** Control and direction characters in a title
  are written out as escapes, and it is cut at :data:`TITLE_LENGTH`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Mapping, NamedTuple

from . import continuity
from .fsio import epoch_of
from .host_claude import actor_from_env
from .open_work import _UNREADABLE, _count, _marked_private, _writer, repository, written_out
from .project import latest_origin, load_activity, load_lifecycle
from .store import SessionHandle, SessionStore

ROWS = 20
TITLE_LENGTH = 100
DOCUMENT_LIMIT = 4 * 1024 * 1024
RECORD_LIMIT = 256 * 1024  #: a longer file is no receipt
GIT_SECONDS = 20
KINDS = ("plan", "audit", "review", "decision")

HEADING = "Documents of this project with no record that they left this computer, newest first:"
NONE = "No document of this project stands here without a record that it went elsewhere."
KNOWN = ("Known here: the records that publish left in the sessions this list reads, and the remote branches at the "
         "last fetch. What it wrote into documentation/ counts as gone, pushed or not. A copy made by hand is not "
         "known.")
KNOWN_WITHOUT_GIT = ("Known here: the records that publish left in the sessions this list reads. What it wrote into "
                     "documentation/ counts as gone, pushed or not. The remote branches could not be read. A copy made "
                     "by hand is not known.")
SWITCHED_OFF = ("The session store is switched off here (CLAUDNA_SESSION_STORE=0): "
                "documents saved while it is off can be missing.")

_KEY = re.compile(r"([A-Za-z_]+):(.*)")
_DAY = re.compile(r"\d{4}-\d\d-\d\d", re.ASCII)
_PART = re.compile(r"\d\d_.*\.md", re.ASCII)
_TAGGED = re.compile(r"^tags:.*(?:\n\s*-.*)*", re.MULTILINE)
_RECORD_SUFFIXES = ("", ".json", ".jsonl", ".md", ".txt", ".yaml", ".yml", ".toml")
DOCS = "documentation/"
WENT_OUT = ("published", "posted", "exported", "uploaded")  #: the only words that say that a document went out
RESULT = ("result", "destination")  #: the parts of a receipt that speak of its source without naming it
_PLACES = (("the vault", re.compile(r"(?:the )?vault(?::\s.*)?", re.IGNORECASE)),
           (DOCS, re.compile(r"(?:.*/)?documentation/.*")),
           ("Notion", re.compile(r"https://(?:[\w-]+\.)*notion\.(?:so|site|com)/\S*")),
           ("GitHub", re.compile(r"https://[^/\s]+/[^/\s]+/[^/\s]+/issues/\d+")))  # with a # it is a comment
_ADDRESS = re.compile(r"https://[^/\s]+/[^/\s]+/[^/\s]+/(?:issues|pull)/\d|https://(?:[\w-]+\.)*notion\.|"
                      r"\bdocumentation/")
_MENTIONS = (("Notion", re.compile(r"\bnotion\b", re.IGNORECASE)),
             ("GitHub", re.compile(r"/(?:issues|pull)/\d|\bgithub\b", re.IGNORECASE)),
             (DOCS, re.compile(r"\bdocumentation/")),
             ("the vault", re.compile(r"\bvault\b", re.IGNORECASE)))
_NO_SUCCESS = re.compile(r"(?<![a-z])(?:failed|failure|fails|errors?|unknown|uncertain|partial|rejected|refused|"
                         r"blocked|unavailable|cancell?ed|pending|skipped|declined|denied|aborted|dry[-_ ]?run|"
                         r"not)(?![a-z])",
                         re.IGNORECASE)
_HASH = re.compile(r"\b[0-9a-f]{64}\b")
_FIELD = re.compile(r"\s*(?:[-*+]\s+)?([^:]{1,40}):[*_`]*\s+(.*)")
_AROUND = " \t\r`*\"'<>,;"
_SERVER = re.compile(r"(?!file:)[^/\s]+:")


class Claim(NamedTuple):
    """What one part of a record says went out."""
    documents: set[str]
    hashes: set[str]
    places: list[tuple[str, str]]
    kept: bool  #: it names the private area and nothing outside


class Record(NamedTuple):
    said: str
    hashes: set[str]
    place: str | None  #: a place outside that it names, whatever it says of it
    claims: list[Claim]


@dataclass
class Document:
    path: Path
    kind: str
    title: str
    date: str
    written: float
    security: bool
    data: bytes
    session: SessionHandle
    folder: str
    place: str | None = None
    cannot_tell: str | None = None


def _value(raw: str) -> str:
    """A header's plain or quoted value, without a comment behind it."""
    raw = raw.strip()
    if quoted := re.match(r'"(?:[^"\\]|\\.)*"', raw):
        try:
            return str(json.loads(quoted[0]))
        except ValueError:
            return quoted[0][1:-1]
    if quoted := re.match(r"'((?:[^']|'')*)'", raw):
        return quoted[1].replace("''", "'")
    return "" if raw[:1] in ("|", ">", "#") else re.split(r"\s#", raw)[0].strip()


def _header(data: bytes) -> tuple[dict[str, str], str] | None:
    """The header's fields and its text. None: the file has none. ValueError: it can't be read."""
    if not re.match(rb"---[ \t]*\r?\n", data):
        return None
    lines = data.decode("utf-8").replace("\r\n", "\n").split("\n")
    end = next((number for number, line in enumerate(lines[1:], 1) if line.rstrip() == "---"), None)
    if end is None:
        raise ValueError("the header has no end")
    fields: dict[str, str] = {}
    for line in lines[1:end]:
        if match := _KEY.fullmatch(line):
            fields.setdefault(match[1], _value(match[2]))
    return fields, "\n".join(lines[1:end])


def _read(path: Path, limit: int) -> tuple[bytes, float]:
    """A regular file's bytes and when it was written. Never through a link."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        facts = os.fstat(stream.fileno())
        if not stat.S_ISREG(facts.st_mode) or facts.st_size > limit:
            raise ValueError("not a regular file of a readable size")
        return stream.read(limit + 1), facts.st_mtime


def _files(top: Path, left: dict) -> Iterator[Path]:
    """Every file below ``top``. A link or a folder that can't be opened is counted, not followed."""
    def lost(_error):
        left["unreadable"] += 1

    if top.is_symlink():
        lost(None)
        return
    for directory, folders, names in os.walk(top, onerror=lost if top.exists() else None):
        for name in folders:
            if (Path(directory) / name).is_symlink():
                lost(None)
        yield from (Path(directory) / name for name in sorted(names))


def _document(path: Path, owner: SessionHandle, folder: str, left: dict) -> Document | None:
    """The document at ``path``, or None after counting why it is none."""
    try:
        data, written = _read(path, DOCUMENT_LIMIT)
        header = _header(data)
    except (OSError, ValueError):
        left["unreadable"] += 1
        return None
    if header is None:
        left["no_header"] += 1
        return None
    fields, text = header
    place = path.relative_to(owner.paths.artifacts).parts[:-1]
    kind = fields.get("type", "")
    if place[:1] == ("investigations",) and kind in (*KINDS, "knowledge"):
        kind = "investigation"
    elif kind not in KINDS:
        left["other_kinds"] += 1
        return None
    title = written_out(fields.get("title", "").strip() or path.stem)
    if len(title) > TITLE_LENGTH:
        title = title[:TITLE_LENGTH - 1].rstrip() + "…"
    days = [match[0] for key in ("created", "updated") if (match := _DAY.match(fields.get(key, "")))]
    date = max(days) if days else datetime.fromtimestamp(written, timezone.utc).strftime("%Y-%m-%d")
    tagged = _TAGGED.search(text)
    security = "security" in place or bool(tagged and re.search(r"\bsecurity\b", tagged[0]))
    return Document(path, kind, title, date, written, security, data, owner, folder)


def _families(paths: list[Path]) -> list[list[Path]]:
    """The files of each document: a folder's only ``00_`` file with its parts behind it, every other file alone."""
    folders: dict[Path, list[Path]] = {}
    for path in paths:
        folders.setdefault(path.parent, []).append(path)
    found = []
    for beside in folders.values():
        masters = [path for path in beside if path.name.startswith("00_")]
        parts = [path for path in beside if _PART.fullmatch(path.name)] if len(masters) == 1 else []
        found += [masters + [path for path in parts if path not in masters]] if parts else []
        found += [[path] for path in beside if path not in parts]
    return found


def _tree(text: str) -> object:
    """A record as parts within parts: JSON as it is, any other text as blocks of lines, a row as its cells."""
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        pass
    blocks: list[list] = [[]]
    for line in text.splitlines():
        if not line.strip():
            blocks.append([])
        elif line.startswith("{"):
            try:
                blocks[-1].append(json.loads(line))
            except (ValueError, RecursionError):
                blocks[-1].append(line)
        else:
            fields = [(cell, _FIELD.fullmatch(cell)) for cell in line.split("|")]
            cells = [{field[1].strip(_AROUND): field[2]} if field else cell for cell, field in fields]
            blocks[-1].append(cells if len(cells) > 1 else cells[0])
    return blocks


def _said(node: object) -> Iterator[str]:
    """What a part says, value by value. A key without a value, such as ``"error": null``, says nothing."""
    if isinstance(node, dict):
        for key, inner in node.items():
            if inner:
                yield from _of_key(key, inner)
                yield from _said(inner)
    elif isinstance(node, list):
        for inner in node:
            yield from _said(inner)
    elif node is not None:
        yield str(node).rstrip(_AROUND + ".").lstrip(_AROUND)


def _of_key(key: str, inner: object) -> tuple[str, ...]:
    return (f"{key}:", key) if inner is True or "/" in key or key.lower() == "vault" else (f"{key}:",)


def _told(node: object, artifacts: re.Pattern) -> tuple[list[str], bool]:
    """What a part says of the document in it or over it, and whether it names one.

    A part within it that names none, such as a slice, a finding or a review, has a result of its own: it gives its
    words of failure and its hashes only, unless it is called one of ``RESULT``.
    """
    if not isinstance(node, (dict, list)):
        said = list(_said(node))
        return said, any(map(artifacts.fullmatch, said))
    told, names = [], False
    for key, inner in node.items() if isinstance(node, dict) else ((None, inner) for inner in node):
        if key is not None and not inner:
            continue
        said, named = _told(inner, artifacts)
        if key is not None:
            said, named = [*_of_key(key, inner), *said], named or bool(artifacts.fullmatch(key))
        if not (named or _is_result(inner, key)):
            said = [value for value in said if _NO_SUCCESS.search(value) or _HASH.fullmatch(value)]
        told += said
        names = names or named
    return told, names


def _is_result(part: object, key: str | None) -> bool:
    """Whether a part that names no document speaks of the one over it: a value, a line such as "Status: posted"."""
    if not isinstance(part, (dict, list)):
        return True
    if key is not None:
        return key.lower() in RESULT
    if isinstance(part, dict):
        return len(part) == 1
    return any(isinstance(line, dict) and len(line) == 1 and next(iter(line)).lower() in RESULT for line in part)


def _repeats(node: object, artifacts: re.Pattern) -> bool:
    """Whether a list in this part names documents in more than one entry, such as the rows of a table."""
    inner = list(node.values()) if isinstance(node, dict) else node if isinstance(node, list) else []
    naming = [one for one in inner if any(map(artifacts.fullmatch, _said(one)))]
    return isinstance(node, list) and len(naming) > 1 or any(_repeats(one, artifacts) for one in naming)


def _statements(node: object, above: list[str], artifacts: re.Pattern) -> Iterator[list[str]]:
    """What a record says of one document at a time: the largest part that names one once, and what stands over it."""
    named = {value for value in _said(node) if artifacts.fullmatch(value)}
    if len(named) < 2 and not _repeats(node, artifacts):
        if named:
            yield above + _told(node, artifacts)[0]
        return
    keyed = isinstance(node, dict)
    parts = [({key: inner}, inner, [f"{key}:"]) for key, inner in node.items()] if keyed else [
        (inner, inner, []) for inner in node]
    apart, beside = [], []
    for part, inner, key in parts:
        documents = {value for value in _said(part) if artifacts.fullmatch(value)}
        if len(documents) > 1 or _repeats(inner, artifacts):
            apart.append((inner, key))
        elif documents:
            apart.append((part, []))
        else:
            beside += _told(part, artifacts)[0]
    # What stands beside one list of documents is said of them all. Beside documents one by one, it can be anybody's.
    of_all = keyed and len(apart) == 1
    shared = [value for value in beside if not _HASH.search(value) and (of_all or _NO_SUCCESS.search(value))]
    for part, key in apart:
        yield from _statements(part, above + shared + key, artifacts)


def _record(text: str, titles: set[str], root: str) -> Record:
    """A file that may be a receipt, read once. A path and a listed title are no words of it."""
    tree = _tree(text)
    try:
        said = list(_said(tree))
        statements = list(_statements(tree, [], re.compile(re.escape(root) + r"/.*/artifacts/.*\.md")))
    except RecursionError:
        said, statements = [text], []
    claims = []
    for values in statements:
        inside = [value for value in values if value.startswith(root + "/")]
        outside = [value for value in values if not value.startswith(root + "/")]
        words = " ".join(word for value in outside if value not in titles for word in value.split() if "/" not in word)
        if _NO_SUCCESS.search(words) or not any(value.lower() in WENT_OUT for value in outside):
            continue
        places = [(name, value) for name, pattern in _PLACES for value in outside if pattern.fullmatch(value)]
        private = any(re.search(r"\bartifacts?\b(?!.*[:/])", value, re.IGNORECASE) for value in outside)
        if not (private and places):
            hashes = {found for value in values for found in _HASH.findall(value)}
            kept = (private or len(inside) > 1) and not any("/" in value for value in outside)
            claims.append(Claim(set(inside), hashes, places, kept))
    others = "\n".join(value for value in said if not value.startswith(root + "/"))
    words = " ".join(word for word in re.sub(re.escape(root) + r"/\S*", " ", others).split()
                     if "/" not in word or _ADDRESS.search(word))
    place = next((name for name, pattern in _MENTIONS if pattern.search(words)), None)
    return Record("\n".join(said), set(_HASH.findall(text)), place, claims)


def _judge(document: Document, records: list[Record], published: float | None, folder: Path) -> None:
    """Set the place the document went to, or why that can't be told, from the records that name it."""
    digest, named = hashlib.sha256(document.data).hexdigest(), str(document.path)
    older = missing = unclear = unnamed = kept = None
    for record in records:
        for claim in record.claims:
            if digest not in claim.hashes:
                older = older or (claim.places and claim.hashes and named in claim.documents and claim.places[0][0])
            elif claim.places:
                place, target = claim.places[0]
                if place != DOCS or _there(target, document, folder):
                    document.place = place
                    return
                missing = True
            elif claim.kept:
                kept = True
            else:
                unnamed = True
        if digest in record.hashes or (record.hashes and named in record.said):
            unclear = unclear or record.place
    if older:
        document.cannot_tell = f"what went to {older} is not the text it has now"
    elif missing:
        document.cannot_tell = f"it went to {DOCS}, and the file is not there now"
    elif unclear:
        document.cannot_tell = f"a record of it names {unclear} and does not clearly say that it went there"
    elif unnamed:
        document.cannot_tell = "a record says that it went out and names no place that this list knows"
    elif published is not None and published >= document.written and not kept:
        document.cannot_tell = "publish ran in its session and left no record of it"


def _there(target: str, document: Document, folder: Path) -> bool:
    """Whether the file that a receipt names, or this document in the folder that it names, is there still."""
    return any(os.path.isfile(path) for base in {folder, *folder.parents, Path(document.folder)}
               for path in (base / target, base / target / document.path.name))


def _published(owner: SessionHandle) -> float | None:
    """When ``publish`` last started in this session, as far as its activity is still kept."""
    moments = [epoch_of(event["ts"]) for index in owner.paths.segment_indices()
               for event in load_activity(owner.paths, index).events
               if event["kind"] == "skill.invoked" and event["data"]["skill"].split(":")[-1] == "publish"]
    return max(moments, default=None)


def _on_remote_branches(folder: Path) -> set[str] | None:
    """The IDs of every file on a branch of a remote server, as of the last fetch. None: Git could not say.

    A remote that is a folder is none: it can be on this computer.
    """
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0")
    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "--no-pager", "--no-replace-objects", "-c", "core.fsmonitor=false", "-C",
                               str(folder), *args], capture_output=True, env=env, check=False, timeout=GIT_SECONDS)
    try:
        remotes = git("config", "--null", "--get-regexp", r"^remote\..*\.url$")
        if remotes.returncode not in (0, 1):
            return None
        pairs = [os.fsdecode(entry).partition("\n") for entry in remotes.stdout.split(b"\0")]
        servers = {key[len("remote."):-len(".url")] for key, _, address in pairs if _SERVER.match(address)}
        if not servers:
            return set()
        result = git("rev-list", "--objects", "--no-walk", *(f"--remotes={name}" for name in sorted(servers)))
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode:
        return None
    return {line.split(b" ", 1)[0].decode("ascii") for line in result.stdout.splitlines()}


def _in_repository(folder: Path) -> bool:
    return any(continuity._repository_boundary(directory) for directory in (folder, *folder.parents))


def _place_of(owner: SessionHandle, events: list[dict], project: str) -> tuple[str, str | None]:
    """Where a session stands: ``here`` with its folder, ``gone``, ``unproven`` or ``elsewhere``."""
    named = [latest_origin(events).get("cwd")]
    try:
        context = continuity._read_context(owner)
    except _UNREADABLE:
        context = None
    named += [scope["value"] for scope in (context or {}).get("scopes", ()) if scope["kind"] == "workspace"]
    folders = [Path(value) for value in named if isinstance(value, str) and os.path.isabs(value)]
    gone = False
    for folder in folders:
        try:
            scope = continuity.canonical_scope(f"workspace:{folder}")
        except _UNREADABLE:
            gone = True
            continue
        if repository(Path(scope["value"]))[0] == project:
            shared = continuity._session_scope_privacy(owner, scope) == "public"
            return ("here", scope["value"]) if shared else ("unproven", None)
    return ("unproven" if not folders else "gone" if gone else "elsewhere"), None


def unpublished(store: SessionStore, env: Mapping[str, str], *, folder: Path | None = None) -> dict:
    """The documents of the project at ``folder`` without a record that they went elsewhere, and what was left out."""
    folder = (folder or Path.cwd()).resolve()
    project, name = repository(folder)
    actor = actor_from_env(env)
    caller = (actor["fleet"], actor["bot_id"]) if actor["kind"] == "bot" else None
    left = dict.fromkeys(("older", "other_kinds", "no_header", "unreadable", "handoffs", "folder_gone", "bots",
                          "others", "unrecorded", "unproven"), 0)
    rows: list[list[Document]] = []
    receipts: list[str] = []
    published: dict[str, float | None] = {}
    for sid in store.session_ids():
        owner = store.session(sid)
        apart = dict.fromkeys(left, 0)
        try:
            continuity._validate_session_location(owner)
            events = load_lifecycle(owner.paths).events
            if _marked_private(owner, events):
                continue
            files = list(_files(owner.paths.artifacts, apart))
            markdown = [path for path in files if path.suffix == ".md"]
            saved = owner.paths.handoff.is_file()
            if not (files or saved or apart["unreadable"]):
                continue
            where, shared = _place_of(owner, events, project)
            if where == "elsewhere":
                continue
            if where != "here":
                left[{"gone": "folder_gone"}.get(where, where)] += len(_families(markdown))
                continue
            writer = _writer(owner, events, caller)
            if writer != ("own" if caller else "person"):
                left["others" if caller else {"bot": "bots"}.get(writer, "unrecorded")] += len(_families(markdown))
                continue
            published[sid] = _published(owner)
        except _UNREADABLE:
            left["unproven"] += 1
            continue
        found, notes = {}, []
        for path in files:
            text = None
            if path.suffix in _RECORD_SUFFIXES:
                try:
                    text = _read(path, RECORD_LIMIT)[0].decode("utf-8")
                except (OSError, ValueError):
                    pass  # a document's own reading, below, counts it
            counted = dict(apart)
            document = _document(path, owner, shared, apart) if path.suffix == ".md" else None
            if document:
                found[path] = document
            elif text is not None and _HASH.search(text):
                notes.append(text)
                apart.update(counted)  # a receipt is no document that is missing from the list
        apart["handoffs"] = int(saved)
        for key, number in apart.items():
            left[key] += number
        receipts += notes
        rows += [[found[path] for path in family] for family in _families(list(found))]
    names = {document.title for family in rows for document in family}
    records = [_record(text, names, str(store.root)) for text in receipts]
    remote = _on_remote_branches(folder) if _in_repository(folder) else set()
    length = len(next(iter(remote))) if remote else 0
    digest = {40: hashlib.sha1, 64: hashlib.sha256}.get(length)
    elsewhere: dict[str, int] = {}
    entries = []
    for family in rows:
        for document in family:
            _judge(document, records, published[document.session.sid], folder)
            if document.place is None and digest:
                if digest(b"blob %d\0" % len(document.data) + document.data).hexdigest() in remote:
                    document.place, document.cannot_tell = "a remote branch", None
        rest = [document for document in family if document.place is None]
        if not rest:
            elsewhere[family[0].place] = elsewhere.get(family[0].place, 0) + 1
            continue
        first = family[0]
        entries.append((max((document.date, document.written) for document in rest), {
            "kind": first.kind, "title": first.title, "date": max(document.date for document in rest),
            "path": str(first.path) if first.place is None else None, "session": first.session.sid,
            "folder": first.folder, "security": any(document.security for document in rest),
            "parts": [{"title": part.title, "path": str(part.path)} for part in rest if part is not first],
            "cannot_tell": next((document.cannot_tell for document in rest if document.cannot_tell), None)}))
    entries.sort(key=lambda entry: entry[0], reverse=True)
    left["older"] = max(0, len(entries) - ROWS)
    documents = [{"number": number, **entry} for number, (_, entry) in enumerate(entries[:ROWS], 1)]
    return {"project": written_out(name), "documents": documents, "elsewhere": elsewhere, "left_out": left,
            "remote_branches_read": remote is not None,
            "notes": [SWITCHED_OFF] if env.get("CLAUDNA_SESSION_STORE") == "0" else []}


def _left_out(data: dict) -> list[str]:
    left, places = data["left_out"], data["elsewhere"]
    went = ", ".join(f"{number} {place}" for place, number in sorted(places.items(), key=lambda item: (-item[1], item)))
    return [*_count(left["older"], "older one", "older ones"),
            *([f"{sum(places.values())} that went elsewhere ({went})"] if places else []),
            *_count(left["other_kinds"], "of another kind", "of other kinds"),
            *_count(left["no_header"], "without a header", "without a header"),
            *_count(left["unreadable"], "that could not be read", "that could not be read"),
            *_count(left["handoffs"], "handoff", "handoffs"),
            *_count(left["folder_gone"], "whose folder is gone", "whose folders are gone"),
            *_count(left["bots"], "of a bot", "of bots"),
            *_count(left["others"], "of somebody else", "of others"),
            *_count(left["unrecorded"], "without a recorded writer", "without a recorded writer"),
            *_count(left["unproven"], "whose session could not be checked", "whose sessions could not be checked")]


def _row(entry: dict) -> str:
    said, parts = [], len(entry["parts"])
    if parts:
        said.append(f"and {parts} part{'s' * (parts > 1)}" if entry["path"] else f"{parts} of its parts")
    said += [f"cannot tell: {entry['cannot_tell']}"] if entry["cannot_tell"] else []
    return (f"{entry['number']:>2}  {entry['kind']:<13}  {entry['date']}  {entry['title']}"
            + (f" ({'; '.join(said)})" if said else ""))


def render(data: dict) -> list[str]:
    """Plain lines for a person: the numbered rows, what was left out, and what this list can know."""
    rows, left = data["documents"], _left_out(data)
    return [*data["notes"], *([HEADING, "", *map(_row, rows)] if rows else [NONE]),
            *([""] if rows or left else []), *([f"Not shown: {', '.join(left)}."] if left else []),
            KNOWN if data["remote_branches_read"] else KNOWN_WITHOUT_GIT]
