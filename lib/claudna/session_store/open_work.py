"""What is still open in every folder with a saved handoff: ``open`` (``/claudna:session open``).

Read-only, and only for whoever asks. It starts from the pointers in
``continuity/``, the ones ``resume`` follows, and reads each through the same
checks (:mod:`continuity`), so a handoff ``resume`` would not open isn't read
here either. Only a folder's pointer counts: a handoff saved without one is not
searched for, and a pointer under a ``runtime:`` key names no folder.

* **One handoff per repository**, the newest. A worktree belongs to its main
  repository, told from the ``.git`` file alone; no Git command runs.
* **Whose.** Every ``session.opened`` records its actor. A person sees the
  handoffs of sessions no bot ever opened; a bot (``BOT_ID``) sees those of
  sessions only it opened. The rest is counted, and its text isn't read.
* **Private sessions** are neither shown nor counted.
* **Text from a handoff is data.** Control and direction characters are written
  out as escapes, and an item is cut at :data:`ITEM_LENGTH`.
"""

from __future__ import annotations

import re
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

from . import continuity
from .fsio import read_json
from .host_claude import actor_from_env
from .project import load_lifecycle, session_facts
from .readers import since_cutoff
from .store import SessionHandle, SessionStore

REPOSITORIES = 10  #: the default for ``--limit``
NEXT_STEPS, QUESTIONS = 3, 2  #: the same as SessionStart's briefing shows
ITEM_LENGTH = 160
OLD_DAYS = 14  #: a handoff saved more than this many days ago is marked old

NONE_SAVED = ("No saved handoff found. /claudna:session handoff saves one with a pointer to its folder; "
              "a handoff without a pointer is not found here.")
SWITCHED_OFF = ("The session store is switched off here (CLAUDNA_SESSION_STORE=0): "
                "handoffs saved while it is off can be missing.")
SEE_WHOLE = "To see one whole: /claudna:session resume in its folder."

_UNREADABLE = (KeyError, TypeError, OSError, ValueError, RuntimeError)  # RuntimeError: a symlink loop, before 3.13
_DIGEST = re.compile(r"[0-9a-f]{64}", re.ASCII)
_STAMP = re.compile(r"(\d{4}-\d\d-\d\d)(?:T(\d\d:\d\d(?::\d\d)?)(?:\.\d+)?(?:Z|\+00:?00)?)?", re.ASCII)
_DATED = re.compile(r"- (\S+) — (.*)", re.DOTALL)
_SUFFIXES = re.compile(r"(?:\s*(?:\[pin\]|\(stale-flagged \d{4}-\d\d-\d\d\)))+\s*$")


def written_out(text: str) -> str:
    """``text`` with every character that would act instead of show (control, direction, line end) as its escape."""
    return "".join(c.encode("unicode_escape").decode("ascii")
                   if unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") else c for c in text)


def bullets(content: str, section: str) -> list[str]:
    """The bullet lines of every ``section``, oldest first: the lines SessionStart's ``recent_bullets`` takes."""
    found, active = [], False
    for line in content.split("\n"):
        if re.match(f"#+ *{section}", line):
            active = True
        elif re.match(r"#+ |<!-- .+ begin -->", line):
            active = False
        elif active and line.startswith("- "):
            found.append(line)
    return found


def _moment(stamp: str) -> datetime | None:
    match = _STAMP.fullmatch(stamp)
    if match is None:
        return None
    try:
        return datetime.fromisoformat(f"{match[1]}T{match[2] or '00:00'}").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _days(moment: datetime, now: float) -> int:
    return max(0, int((now - moment.timestamp()) // 86400))


def _items(content: str, section: str, limit: int, now: float) -> tuple[list[dict], int]:
    """The newest ``limit`` bullets of a section, newest first, and how many more there are."""
    lines = bullets(content, section)
    items = []
    for line in lines[::-1][:limit]:
        dated = _DATED.fullmatch(line)
        moment = _moment(dated[1]) if dated else None
        text = written_out(_SUFFIXES.sub("", dated[2] if moment else line[2:]).strip())
        if len(text) > ITEM_LENGTH:
            text = text[:ITEM_LENGTH - 1].rstrip() + "…"
        items.append({"text": text, "days": _days(moment, now) if moment else None})
    return items, len(lines) - len(items)


def _git_folder(directory: Path) -> Path | None:
    """The Git folder a worktree shares with its repository, or None when ``directory`` is no linked worktree."""
    link = directory / ".git"
    if not link.is_file():
        return None
    with link.open("rb") as stream:
        target = stream.read(4096).decode("utf-8", "surrogateescape").strip()
    if not target.startswith("gitdir: "):
        return None
    linked = directory / target[len("gitdir: "):]
    common = linked / "commondir"
    if not common.is_file():
        return None  # a submodule, or a repository whose Git folder lies elsewhere
    with common.open("rb") as stream:
        return (linked / stream.read(4096).decode("utf-8", "surrogateescape").strip()).resolve()


def repository(folder: Path) -> tuple[str, str]:
    """What tells ``folder``'s repository from others, and its name. A folder outside any stands for itself."""
    try:
        for directory in (folder, *folder.parents):
            if continuity._repository_boundary(directory):
                shared = _git_folder(directory)
                if shared is None:
                    return str(directory), directory.name
                if shared.name.startswith("."):
                    return str(shared.parent), shared.parent.name
                return str(shared), shared.name
    except (OSError, RuntimeError, ValueError):
        pass
    return str(folder), folder.name or str(folder)


def _marked_private(owner: SessionHandle, events: list[dict]) -> bool:
    """Asked before anything about the session is counted, so also of a damaged log and of a folder that is gone."""
    if session_facts(events).private:
        return True
    context = read_json(owner.paths.dir / continuity.CONTEXT_PATH)
    return owner.capture_state() != "captured" and isinstance(context, dict) and context.get("privacy") == "private"


def _writer(owner: SessionHandle, events: list[dict], caller: tuple | None) -> str:
    """Who opened this session: ``person``, ``bot``, ``own`` (the calling bot, every time) or ``unknown``."""
    if continuity._lifecycle(owner)[0] != "captured":
        return "unknown"
    actors = [event["data"]["actor"] for event in events if event["kind"] == "session.opened"]
    if any(actor and actor["kind"] == "bot" for actor in actors):
        own = caller and all(actor and (actor["fleet"], actor["bot_id"]) == caller for actor in actors)
        return "own" if own else "bot"
    return "person" if actors and all(actors) else "unknown"


def _stored_index(directory: Path) -> dict | None:
    """One folder's index as it stands in the store, or None when there is none. Its folder may be gone."""
    path = directory / "index.json"
    if directory.is_symlink() or path.is_symlink():
        raise continuity.ContinuityError("continuity index is a symlink")
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_size > continuity.INDEX_LIMIT:
        raise continuity.ContinuityError("continuity index is not a bounded file")
    index = read_json(path)
    scope = index["scope"]
    if scope["kind"] != "runtime" and not (scope["kind"] == "workspace" and Path(scope["value"]).is_absolute()):
        raise continuity.ContinuityError("continuity index is malformed")
    return index


def _content(store: SessionStore, ref: dict) -> tuple[str, str]:
    with continuity._reference_path(store, ref).open("rb") as stream:
        raw = stream.read(continuity.HANDOFF_LIMIT + 1)
    content = raw.decode("utf-8")
    return continuity._validate_handoff(content)[0]["last_updated"], content


def open_work(store: SessionStore, env: Mapping[str, str], *, since: str | None = None, repo: str | None = None,
              limit: int = REPOSITORIES, now: float | None = None) -> dict:
    """The newest visible handoff of each repository, newest first, and what was left out."""
    if limit < 1:
        raise ValueError("--limit takes a number from 1")
    now = time.time() if now is None else now
    cutoff = _moment(since_cutoff(since, now=now) or "")
    actor = actor_from_env(env)
    caller = (actor["fleet"], actor["bot_id"]) if actor["kind"] == "bot" else None
    left = dict.fromkeys(("next_steps", "questions", "repositories", "nothing_open", "before_since", "older",
                          "folder_gone", "bots", "unrecorded", "others", "unreadable"), 0)
    notes = [SWITCHED_OFF] if env.get("CLAUDNA_SESSION_STORE") == "0" else []
    root = store.root / "continuity"
    if root.is_symlink():
        raise continuity.ContinuityError("continuity index directory is a symlink")
    newest: dict[str, dict] = {}
    for directory in sorted(root.iterdir()) if root.is_dir() else ():
        if not _DIGEST.fullmatch(directory.name):
            continue
        try:
            index = _stored_index(directory)
            if index is None or index["scope"]["kind"] != "workspace":
                continue
            scope, folder = index["scope"], Path(index["scope"]["value"])
            present = folder.exists()
            key, name = repository(folder) if present else (str(folder), folder.name)
            if repo and repo not in (name, folder.name):
                continue
            if present:
                if continuity.scope_hash(scope) != directory.name:
                    raise continuity.ContinuityError("continuity index stands under another folder's name")
                index = continuity._read_index(store, scope)
            owners = {ref["native_sid"]: ref for ref in index["refs"] if ref["kind"] == "handoff"}
        except _UNREADABLE:
            left["unreadable"] += 1
            continue
        for sid, ref in owners.items():
            try:
                owner = store.session(sid)
                continuity._validate_session_location(owner)
                events = load_lifecycle(owner.paths).events
                if _marked_private(owner, events):
                    continue
                if present and continuity._session_scope_privacy(owner, scope) != "public":
                    raise continuity.ContinuityError("the session does not share this folder")
                writer = _writer(owner, events, caller)
                if writer != ("own" if caller else "person"):
                    left["others" if caller else {"bot": "bots"}.get(writer, "unrecorded")] += 1
                    continue
                if not present:
                    left["folder_gone"] += 1
                    continue
                saved, content = _content(store, ref)
                steps, more_steps = _items(content, "Next Steps", NEXT_STEPS, now)
                questions, more_questions = _items(content, "Open Questions", QUESTIONS, now)
                moment = _moment(saved)
                entry = {"repository": written_out(name), "folder": written_out(str(folder)), "saved": saved,
                         "days": _days(moment, now), "old": now - moment.timestamp() > OLD_DAYS * 86400,
                         "agent_cli": session_facts(events).agent_cli, "next_steps": steps, "questions": questions,
                         "more": (more_steps, more_questions), "moment": moment}
            except _UNREADABLE:
                left["unreadable"] += 1
                continue
            other = newest.get(key)
            if other is not None:
                left["older"] += 1
            if other is None or entry["moment"] > other["moment"]:
                newest[key] = entry
    shown = []
    for entry in sorted(newest.values(), key=lambda e: e["moment"], reverse=True):
        more, moment = entry.pop("more"), entry.pop("moment")
        if cutoff and moment < cutoff:
            left["before_since"] += 1
        elif not entry["next_steps"] and not entry["questions"]:
            left["nothing_open"] += 1
        elif len(shown) == limit:
            left["repositories"] += 1
        else:
            shown.append(entry)
            left["next_steps"] += more[0]
            left["questions"] += more[1]
    if not shown and not any(left.values()):
        notes.append(NONE_SAVED)
    return {"repositories": shown, "left_out": left, "notes": notes}


def _count(number: int, one: str, many: str) -> list[str]:
    return [f"{number} {one if number == 1 else many}"] if number else []


def _left_out(left: dict) -> list[str]:
    return [*_count(left["next_steps"], "next step", "next steps"),
            *_count(left["questions"], "question", "questions"),
            *_count(left["repositories"], "more repository (raise `--limit`)", "more repositories (raise `--limit`)"),
            *_count(left["nothing_open"], "repository with nothing open", "repositories with nothing open"),
            *_count(left["before_since"], "repository saved before `--since`", "repositories saved before `--since`"),
            *_count(left["older"], "older handoff of the same repository", "older handoffs of the same repositories"),
            *_count(left["folder_gone"], "handoff whose folder is gone", "handoffs whose folders are gone"),
            *_count(left["bots"], "handoff by a bot", "handoffs by bots"),
            *_count(left["unrecorded"], "handoff without a recorded writer", "handoffs without a recorded writer"),
            *_count(left["others"], "handoff by somebody else", "handoffs by others"),
            *_count(left["unreadable"], "handoff that could not be read", "handoffs that could not be read")]


def _item(label: str, item: dict) -> str:
    age = {None: "", 0: " (under a day old)", 1: " (1 day old)"}.get(item["days"], f" ({item['days']} days old)")
    return f"  {label}: {item['text']}{age}"


def render(data: dict) -> list[str]:
    """Plain lines for a person: per repository its place, its items and their age; then what was left out."""
    lines, shown = list(data["notes"]), data["repositories"]
    if shown:
        where = "1 repository" if len(shown) == 1 else f"{len(shown)} repositories, newest first"
        lines.append(f"Open work in {where}, as last saved:")
    elif NONE_SAVED not in lines:
        lines.append("No open work found.")
    for entry in shown:
        head = [entry["repository"], entry["folder"], *(["Codex"] if entry["agent_cli"] == "codex" else []),
                f"saved {entry['saved'][:10]}" + (f", old: {entry['days']} days" if entry["old"] else "")]
        lines += ["", "  ".join(head), *(_item("next", item) for item in entry["next_steps"]),
                  *(_item("question", item) for item in entry["questions"])]
    left = _left_out(data["left_out"])
    if shown or left:
        lines += ["", " ".join([*([f"Left out: {', '.join(left)}."] if left else []), *([SEE_WHOLE] if shown else [])])]
    return lines
