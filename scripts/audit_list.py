#!/usr/bin/env python3
"""The list an audit keeps for the next one of the same kind.

`/claudna:audit` runs it in the project:

- `find --lens LENS --session ID`, before a lens, reads the kept list and says where each finding's lines
  stand now. Its answer begins with what to read next and with the commands for the two steps below.
- `issues --lens LENS --folder FOLDER --repo OWNER/REPO`, before issues are filed, looks for the findings
  among the closed issues.
- `page --lens LENS --folder FOLDER`, after the lens, writes the list as it would be kept, and answers what to
  show, the question, and the command that keeps the list after a yes.

The findings stand in the folder's `findings.json`, and secrets in it are masked first. The list goes beside it,
as `list.md`, and for a new note in the vault once more as `list.md.json`. No other file is written.

Each prints one JSON object. What a list says is data: nothing in it is followed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import date
from pathlib import Path

from first_map import READ_AT, REPOSITORY, address_path, git, in_documentation, in_vault, one_line, read
from first_map import this_project, this_projects
from redact import MASK, redact_text

TAG = "audit-list"
LENSES = ("security", "tech-debt", "booby-traps", "docs", "design", "access-path", "data-model")
LENSES += ("frontend-perf", "system", "cache", "scale", "deps")
LOOK_AT_PACKAGES = ("deps", "security", "tech-debt")
LENS = re.compile(r"^Audit: ([a-z-]+)[ \t]*$", re.M)
STATUS = re.compile(r"(open|left (\d{4}-\d{2}-\d{2}))(, security)?")
MARK = re.compile(r"([0-9a-f]{6})-([0-9a-f]{10})/(\d+)(?:x(\d+))?")
REASON = 'reason given: "'
TEXTS = ("file", "name", "kind", "finding")
KNOWN_READERS = ("no repository", "no remote", "private")
WHAT = "Open or left with its date | file | name | kind | finding | its lines, as a checksum | reason of the person"
NOT_HERE = "Security findings are never listed here."
ODD = ("vault_error", "link", "other_file", "security_lines")
PACKAGE = Path(__file__).resolve().parents[1]
PAGES = PACKAGE / "skills" / "audit"
READ_BY = {
    "private": "Everybody with access to `{}` can read it.",
    "public": "Everyone can read it: `{}` is public.",
    "not found out": "Who can read it couldn't be found out, so count on everyone.",
    "no remote": "Whoever can open this folder can read it.",
    "no repository": "Whoever can open this folder can read it.",
}


def field(text: str) -> str:
    """A text that stays one field on one line, whatever is in it."""
    return one_line(text).strip().replace("\\", "\\\\").replace("|", "\\|") or "-"


def fields(line: str) -> list[str]:
    """The fields of a line, as they were before `field`."""
    parts, signs = [""], iter(line)
    for sign in signs:
        if sign == "|":
            parts.append("")
        else:
            parts[-1] += next(signs, "") if sign == "\\" else sign
    return [part.strip() for part in parts]


def checksum(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def spots(lines: list[str], mark: re.Match) -> list[int]:
    """The line numbers at which the marked lines stand."""
    first, whole, count = mark[1], mark[2], int(mark[3])
    starts = [i for i, line in enumerate(lines) if line and checksum(line).startswith(first)]
    return [i + 1 for i in starts if checksum("\n".join(lines[i : i + count])).startswith(whole)]


class Files:
    """The files of the repository that Git knows or would add, read once each."""

    def __init__(self, top: str):
        self.top = top
        out = git("ls-files", "-z", "--cached", "--others", "--exclude-standard", cwd=top) or ""
        self.names = sorted({name for name in out.split("\0") if name and self.plain(name)})
        self.texts: dict[str, list[str]] = {}
        self.clean: dict[str, set[str]] = {}

    def plain(self, name: str) -> bool:
        path = os.path.join(self.top, name)
        inside = os.path.realpath(path) == os.path.join(os.path.realpath(self.top), name)
        return inside and os.path.isfile(path)

    def lines(self, name: str) -> list[str]:
        """The lines without their indentation."""
        if name not in self.texts:
            self.texts[name] = [line.strip() for line in read(os.path.join(self.top, name)).split("\n")]
        return self.texts[name]

    def masked(self, name: str, lines: list[str]) -> bool:
        """Whether a secret is masked in one of these lines."""
        if name not in self.clean:
            self.clean[name] = set(redact_text("\n".join(self.lines(name))).split("\n"))
        return any(line not in self.clean[name] for line in lines)

    def mark(self, name: str, span: str) -> str | None:
        """The checksum of some lines, such as "40-48" or "12"; "-" where one is masked, None for no such lines."""
        asked = re.fullmatch(r"(\d+)(?:-(\d+))?", span)
        if not asked or name not in self.names:
            return None
        lines = self.lines(name)[max(int(asked[1]) - 1, 0) : int(asked[2] or asked[1])]
        while lines and not lines[0]:
            lines.pop(0)
        while lines and not lines[-1]:
            lines.pop()
        if not lines:
            return None
        if self.masked(name, lines):
            return "-"
        mark = f"{checksum(lines[0])[:6]}-{checksum(chr(10).join(lines))[:10]}/{len(lines)}"
        times = len(spots(self.lines(name), MARK.fullmatch(mark)))
        return mark + (f"x{times}" if times > 1 else "")


def stand_now(entry: dict, files: Files, renamed: dict[str, str]) -> dict:
    """Where a kept finding's lines stand now."""
    name, mark = entry["file"], MARK.fullmatch(entry["mark"])
    if mark:
        here = spots(files.lines(name), mark) if name in files.names else []
        if here and len(here) >= int(mark[4] or 1):
            return {"lines": "same", "at": f"{name}:{here[0]}"}
        if not here:
            others = [f"{other}:{n}" for other in files.names if other != name for n in spots(files.lines(other), mark)]
            if len(others) == 1:
                return {"lines": "same", "at": others[0]}
    name = name if name in files.names else renamed.get(name)
    if name not in files.names:
        return {"lines": "no file", "at": None}
    return {"lines": "changed" if mark else "not kept", "at": name}


def renames(commit: str, top: str) -> dict[str, str]:
    """Old name to new name, as Git sees it; empty when the commit isn't in this copy."""
    out = git("diff", "-M", "--diff-filter=R", "--name-status", "-z", commit, "HEAD", "--", cwd=top) or ""
    parts = out.split("\0")
    return dict(zip(parts[1::3], parts[2::3]))


def parse(text: str, lens: str) -> dict | None:
    """The newest list in a text, when it is one of this lens."""
    marks = list(READ_AT.finditer(text))
    if not marks:
        return None
    text = text[marks[-1].start() :]
    audit, repository = LENS.search(text), REPOSITORY.search(text)
    if not audit or audit[1] != lens:
        return None
    entries = []
    for line in text.split("\n"):
        parts = fields(line)
        status = STATUS.fullmatch(parts[0])
        if not status or len(parts) < 6:
            continue
        reason = parts[6] if len(parts) > 6 else ""
        reason = reason[len(REASON) : -1] if reason.startswith(REASON) else None
        entry = {"n": len(entries) + 1, "status": "left" if status[2] else "open", "date": status[2]}
        entry |= dict(zip(TEXTS, parts[1:5])) | {"reason": reason, "security": bool(status[3])}
        entries.append(entry | {"mark": parts[5], "line": line.strip()})
    found = {"commit": marks[-1][1], "date": marks[-1][2], "entries": entries}
    return found | {"repository": repository[1] if repository else None, "page": ""}


def the_vault() -> tuple[str | None, bool]:
    """The folder of the vault that Claudron uses here, and whether Claudron could say it."""
    try:
        command = ["claudron", "status", "--json"]
        done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=60)
        if done.returncode == 3:  # Claudron is here and a vault isn't
            return None, True
        root = json.loads(done.stdout)["data"]["root"] if done.returncode == 0 else None
    except FileNotFoundError:
        return None, True
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        root = None
    return (root, True) if root and isinstance(root, str) else (None, False)


def next_steps(answer: dict) -> list[str]:
    """What to do now and later, as the first lines of an answer that may be long."""
    last = PAGES / "last-list.md"
    if answer["found"] or any(key in answer for key in ODD):
        now = f"Now, before the lens: read {last}. It says how this answer goes into the report."
    else:
        now = "Nothing is kept from an earlier audit of this kind: say nothing about a list."
    return [
        now,
        f'Before issues are filed: read {last}, part "Before issues are filed".',
        f"After the lens's last step, in the same turn: read {PAGES / 'closing.md'} and follow it. "
        "The lens's report isn't the audit's end, and neither is what was mended after a pick.",
    ]


def ready_commands(lens: str, session: str, host: str) -> dict[str, str]:
    """The commands of the later steps, ready to run: only what stands in `<…>` is filled in."""
    script = ["python3", "-B", str(PACKAGE / "scripts" / "audit_list.py")]
    store = ["python3", "-B", str(PACKAGE / "lib" / "claudna" / "session_store"), "scratch", "--session", session]
    ready = {"folder": shlex.join([*store, "--host", host, "--label", TAG])}
    if not re.fullmatch(r"[\w.-]+", session):
        ready = {}
    if lens in LOOK_AT_PACKAGES:
        ready = {"deps": shlex.join(["python3", "-B", str(PACKAGE / "scripts" / "deps.py"), "read"])} | ready
    for step, more in (("issues", ' --repo "<owner>/<repo>"'), ("page", "")):
        ready[step] = shlex.join([*script, step, "--lens", lens]) + f' --folder "<scratch>"{more}'
    return ready


def find(lens: str, keep_lines: bool = False) -> dict:
    """The kept list of this project and lens: the vault's, else the one in `documentation/`."""
    top, project = this_project()
    vault, known = the_vault()
    answer: dict = {"found": False, "vault": vault, "project": project}
    if not known:
        answer["vault_error"] = "the vault could not be searched"
    if not top or not project["head"]:
        return answer
    place = f"documentation/{TAG}-{lens}.md"
    candidates = []
    if vault and project["name"]:
        notes = in_vault(vault, project["name"], TAG)
        if notes is None:
            answer["vault_error"] = "the vault could not be searched"
        candidates = [("vault", path, parse(text, lens)) for path, text in notes or []]
        candidates.sort(key=lambda item: item[2]["date"] if item[2] else "", reverse=True)
    if lens != "security":
        text, link = in_documentation(top, place)
        if link:
            answer["link"] = link
        candidates.append(("documentation", place, parse(text, lens)))
    for source, path, kept in candidates:
        if not this_projects(kept, top, project):
            if source == "documentation" and os.path.isfile(os.path.join(top, place)) and "link" not in answer:
                answer["other_file"] = place
            continue
        if source == "documentation":  # No security finding is kept there, so such a line is none of the list.
            entries = [entry for entry in kept["entries"] if not entry["security"]]
            if len(entries) < len(kept["entries"]):
                answer["security_lines"] = len(kept["entries"]) - len(entries)
            kept["entries"] = entries
        files, renamed = Files(top), renames(kept["commit"], top)
        for entry in kept["entries"]:
            entry |= stand_now(entry, files, renamed)
            if not keep_lines:
                del entry["mark"], entry["line"]
        found = {"found": True, "source": source, "path": path, "commit": kept["commit"], "date": kept["date"]}
        return answer | found | {"entries": kept["entries"]}
    return answer


def visibility(url: str) -> str:
    """`private` or `public` as GitHub says it, else `not found out`."""
    path = address_path(url) or ""
    host = re.match(r"(?:[a-z+]+://)?(?:[^/@]*@)?([^/:]+)", url)
    if not re.fullmatch(r"[A-Za-z0-9_][\w.-]*/[\w.-]+", path) or not host:
        return "not found out"
    name = path if host[1].lower() in ("github.com", "ssh.github.com") else f"{host[1]}/{path}"
    try:
        command = ["gh", "repo", "view", name, "--json", "visibility"]
        done = subprocess.run(command, capture_output=True, text=True, timeout=20)
        said = json.loads(done.stdout)["visibility"] if done.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        said = None
    return {"PRIVATE": "private", "INTERNAL": "private", "PUBLIC": "public"}.get(said, "not found out")


def in_a_repository(folder: str) -> bool | None:
    """Whether a folder lies in a repository, or None when Git gives no answer about it."""
    env = os.environ | {"LC_ALL": "C", "GIT_DISCOVERY_ACROSS_FILESYSTEM": "1"}
    try:
        command = ["git", "rev-parse", "--show-toplevel"]
        done = subprocess.run(command, cwd=folder, env=env, capture_output=True, text=True, errors="replace")
    except OSError:
        return None
    if done.returncode == 0:
        return True
    return False if re.search(r"^fatal: not a git repository \(or any ", done.stderr, re.M) else None


def addresses(folder: str) -> list[str] | None:
    """Every address a repository fetches from or pushes to, `origin` first, or None when Git gives no answer."""
    remotes = git("remote", cwd=folder)
    if remotes is None:
        return None
    names = sorted(remotes.splitlines(), key=lambda name: name != "origin")
    kinds = (("--all",), ("--push", "--all"))
    said = [git("remote", "get-url", *kind, name, cwd=folder) for name in names for kind in kinds]
    return list(dict.fromkeys("".join(said).splitlines())) if all(said) else None


def readers(folder: str) -> tuple[str, str | None]:
    """Who can read the repository a folder lies in, and its name. The widest of its addresses counts."""
    inside = in_a_repository(folder)
    if inside is False:
        return "no repository", None
    urls = addresses(folder) if inside else None
    if not urls:
        return "not found out" if urls is None else "no remote", None
    seen = [(visibility(url), address_path(url)) for url in urls]
    who = next((s for s in ("public", "not found out") if s in dict(seen)), "private")
    names = list(dict.fromkeys(name for said, name in seen if said == who and name))
    return who, "` or `".join(names[:1] if who == "public" else names) or None


class Refused(Exception):
    """The list can't be written; the text says why."""


def asked(folder: str) -> dict:
    """The folder's findings file, its secrets masked and its form checked."""
    path = os.path.join(folder, "findings.json")
    masked = subprocess.run([sys.executable, "-B", str(PACKAGE / "scripts" / "redact.py"), path], capture_output=True)
    if masked.returncode != 0:
        raise Refused(f"there is no `findings.json` to read and write in {folder}")
    try:
        with open(path, encoding="utf-8") as handle:
            given = json.load(handle)
    except (OSError, ValueError) as error:
        raise Refused(f"the findings file can't be read: {type(error).__name__}") from None
    if not isinstance(given, dict):
        raise Refused("the findings file holds no object")
    findings, kept, gone = (given.get(key, []) for key in ("findings", "kept", "gone"))
    if not all(isinstance(part, list) for part in (findings, kept, gone)):
        raise Refused("`findings`, `kept` and `gone` are lists")
    for number, finding in enumerate(findings, 1):
        if not isinstance(finding, dict) or not all(isinstance(finding.get(key), str) for key in TEXTS):
            raise Refused(f"finding {number} needs `file`, `name`, `kind` and `finding`, each a text")
        if not all(isinstance(finding.get(key, ""), str) for key in ("lines", "left")):
            raise Refused(f"finding {number}: `lines` and `left` are texts")
    return {"findings": findings, "kept": kept, "gone": gone}


def account(given: dict, kept: dict) -> None:
    """Every kept finding is carried on, found again or gone: none drops out without a word."""
    entries = kept.get("entries", [])
    named = [*given["kept"], *given["gone"], *(f["was"] for f in given["findings"] if "was" in f)]
    numbers = {entry["n"] for entry in entries}
    if named and not numbers and "vault_error" in kept:
        say = "the vault gives no answer now, so its list can't be read: run this command again"
        raise Refused(f"{say}; if it gives none again, file nothing and say why")
    if named and not numbers:
        raise Refused("there is no kept list yet: leave out `was`, `kept` and `gone`")
    unknown = [str(n) for n in named if n not in numbers]
    if unknown:
        there = ", ".join(map(str, sorted(numbers)))
        raise Refused(f"the kept list has no finding {', '.join(unknown)}: its entries are {there}")
    missing = [str(n) for n in sorted(numbers - set(named))]
    if missing:
        raise Refused(f"not named in `kept`, `gone` or a `was`: finding {', '.join(missing)} of the kept list")
    left = {entry["n"] for entry in entries if entry["status"] == "left"}
    # A line in `documentation/` leaves no security finding.
    can_leave = [f for f in given["findings"] if kept.get("source") == "vault" or f.get("security") is False]
    opened = [str(f["was"]) for f in can_leave if f.get("was") in left and "left" not in f]
    if opened:
        raise Refused(f"finding {', '.join(opened)} was left: name it in `kept`, or give the new reason in `left`")


def write(path: str, text: str) -> None:
    if os.path.islink(path):
        raise Refused("the file to write is a link")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def shown(line: str) -> str:
    """A line of the list as a person reads it: without its checksum."""
    parts = fields(line)
    return " | ".join(parts[:5] + parts[6:])


def bare(text: str) -> str:
    """A text without what a page or a call puts around a name."""
    return " ".join(re.sub(r"[`*]", "", text).split()).removesuffix("()").casefold()


def one_name_each(given: dict, files: Files) -> None:
    """Every name stands in its file: a search for two names in one finds nothing."""
    wrong = []
    for number, finding in enumerate(given["findings"], 1):
        file, name = finding["file"], bare(finding["name"])
        text = bare(" ".join(files.lines(file))) if file in files.names else ""
        whole = [bare(of_all) for of_all in (file, os.path.basename(file), Path(file).stem)]
        if not text or name in whole or bare(MASK) in name:
            continue
        if not all(part in text for part in re.split(r"\.|::|#", name)):
            wrong.append(str(number))
    if wrong:
        say = "give one name as it stands there, or the file's own name where the finding is about all of it"
        raise Refused(f"finding {', '.join(wrong)}: its `name` doesn't stand in its `file`; {say}")


def closed_issues(repo: str, finding: dict) -> list[tuple[int, str, str]] | None:
    """Number, reason and date of the closed issues with the finding's file and name in title or text, or None."""
    words = [" ".join(re.sub(r'["\\]', " ", finding[key]).split()) for key in ("file", "name")]
    search = " ".join([*(f'"{word}"' for word in words if word), "in:title,body"])
    command = ["gh", "issue", "list", "--repo", repo, "--state", "closed", "--limit", "20"]
    command += [f"--search={search}", "--json", "number,stateReason,closedAt"]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=30)
        rows = json.loads(done.stdout) if done.returncode == 0 else None
        return None if rows is None else [(int(r["number"]), str(r["stateReason"]), r["closedAt"][:10]) for r in rows]
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        return None


def belongs(repo: str, number: int) -> bool:
    """Whether somebody who belongs to the repository opened the issue."""
    script = Path(__file__).resolve().parent / "check_provenance.py"
    command = [sys.executable, "-B", str(script), *repo.split("/"), "issue", str(number)]
    try:
        return subprocess.run(command, capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def issues(lens: str, folder: str, repo: str) -> dict:
    """Which findings may become issues: not one whose issue was turned down before, unless it is a security finding."""
    if not re.fullmatch(r"[A-Za-z0-9_][\w.-]*/[\w.-]+", repo):
        raise Refused("`--repo` is <owner>/<repo>")
    given, kept = asked(folder), find(lens)
    account(given, kept)
    top, _ = this_project()
    if top:
        one_name_each(given, Files(top))
    answer: dict = {"file": [], "not_filed": [], "also": [], "not_searched": []}
    for number, finding in enumerate(given["findings"], 1):
        rows = closed_issues(repo, finding)
        if rows is None:
            answer["not_searched"].append(number)
        down = next((r for r in rows or [] if r[1] == "NOT_PLANNED" and belongs(repo, r[0])), None)
        # One that doesn't say whether it is a security finding counts as one.
        if down and finding.get("security") is False:
            say = f"not filed: #{down[0]} was closed as not planned on {down[2]}"
            answer["not_filed"].append({"finding": number, "say": say})
            continue
        answer["file"].append(number)
        for row in rows or []:
            say = f"#{row[0]}, closed on {row[2]}, names the same place"
            answer["also"].append({"finding": number, "say": say})
    return answer


def copy_to(out: str, target: str) -> str:
    """The command that puts the list into the repository, with its folder where that is missing."""
    folder, copy = os.path.dirname(target), shlex.join(["cp", out, target])
    return copy if os.path.isdir(folder) else f"{shlex.join(['mkdir', folder])} && {copy}"


def question(lens: str, lines: list[str], left_out: int, where: str, who: str, odd: list[str]) -> list[str]:
    """What the person is shown: the list with its numbers, who can read it, and the one question."""
    head = "The list for the next audit:"
    if not lines:
        head = "The list for the next audit is empty: nothing is open and nothing is left."
    show = [head, "", *(f"{number}. {shown(line)}" for number, line in enumerate(lines, 1)), *([""] if lines else [])]
    if left_out:
        odd = [not_in_it(left_out), *odd]
    ask = f"Keep this list for the next `{lens}` audit in {where}? {who}"
    if lines:
        ask += " Name what you want to leave for good, with your reason,"
        ask += f' for example "yes, leave {min(2, len(lines))}: it goes away in May".'
    return [*show, *odd, *([""] if odd else []), ask]


def not_in_it(count: int) -> str:
    return f"Not in this list: {count} security finding{'s' if count > 1 else ''}."


def list_lines(given: dict, entries: list, files: Files, today: str, secret_too: bool) -> tuple[list[str], int]:
    """The lines of the new list, the left ones last, and how many security findings it leaves out."""
    lines, left_out = [], 0
    for number, finding in enumerate(given["findings"], 1):
        # One that doesn't say whether it is a security finding counts as one.
        security = finding.get("security") is not False
        if security and not secret_too:
            left_out += 1
            continue
        mark = files.mark(finding["file"], finding["lines"]) if finding.get("lines") else "-"
        if mark is None:
            say = "give one stretch of a file in this project, such as `17` or `40-48`, or no `lines`"
            raise Refused(f"finding {number}: its `lines` can't be read; {say}")
        status = f"left {today}" if "left" in finding else "open"
        parts = [status + (", security" if security else ""), *(field(finding[key]) for key in TEXTS), mark or "-"]
        if "left" in finding:
            parts.append(f'{REASON}{field(finding["left"])}"')
        lines.append(" | ".join(parts))
    for entry in entries:
        if entry["n"] in given["kept"]:
            if entry["security"] and not secret_too:
                left_out += 1
            else:
                lines.append(entry["line"])
    return sorted(lines, key=lambda line: line.startswith("left ")), left_out


def nothing_to_ask(*show: str) -> dict:
    return {"next": "End your answer with `show`: there is nothing to ask.", "show": [*show]}


def next_step(given: dict) -> str:
    """What comes after the page. A finding has a `left` only once the person has answered."""
    ask = (
        "End your answer with `show`, every line as it stands. Run `keep` only after the person's yes to it. "
        "If `keep` is refused or fails, say that this list isn't kept, and why: "
        "never write its text into a command yourself."
    )
    if any("left" in finding for finding in given["findings"]):
        return f"Has the person said yes to this list? Then run `keep` now, and don't ask again. If not: {ask}"
    return ask


def page(lens: str, folder: str, place: str | None) -> dict:
    """Write the list as it would be kept; answer what to show, and the command that keeps it after a yes."""
    top, project = this_project()
    if not top or not project["head"] or not project["name"]:
        return nothing_to_ask("No list can be kept here for the next audit: the project has no commit or no name.")
    given, kept = asked(folder), find(lens, keep_lines=True)
    if "vault_error" in kept:
        say = "No list is kept for the next audit: the vault gave no answer, so what is kept there isn't known."
        return nothing_to_ask(say)
    vault = kept["vault"]
    place = place or kept.get("source") or ("vault" if vault else "documentation")
    if place == "vault" and not vault:
        raise Refused("there is no vault here")
    who, repository = readers(top if place == "documentation" else vault)
    secret_too = place == "vault" and who in KNOWN_READERS
    if lens == "security" and not secret_too:
        say = "The list of a security audit is kept only in a vault that is known not to be public. None is kept here."
        return nothing_to_ask(say)
    if place == "documentation" and "link" in kept:
        link = kept["link"]
        say = f"`{link['path']}` is a link to `{link['points_to']}`. It is left alone, so no list is kept."
        return nothing_to_ask(say)
    entries = kept.get("entries", [])
    account(given, kept)
    today = date.today().isoformat()
    lines, left_out = list_lines(given, entries, Files(top), today, secret_too)
    dropped = kept.get("security_lines", 0)
    left_out += dropped
    if not lines and not entries and not dropped:
        nothing = "No list is kept for the next audit: there is nothing to put into it."
        return nothing_to_ask(*([not_in_it(left_out)] if left_out else []), nothing)
    text = [f"Read at commit {project['head']} on {today}", f"Repository: {project['repository'] or 'no origin'}"]
    text += [f"Audit: {lens}", "", WHAT, "", "```text", *lines, "```"]
    if place == "documentation":
        name = project["name"]
        head = ["---", f'title: "Audit list: {name}, {lens}"', "type: knowledge", "status: current", "owner: audit"]
        head += [f"created: {today}", f"tags: [{TAG}, {lens}]", f"repos: [{name}]", "---", ""]
        head += [f"# Audit list: {name}, {lens}", ""]
        text = [*head, *text[:4], NOT_HERE, "", *text[4:]]
    body, title = "\n".join(text) + "\n", f"Audit list: {project['name']}, {lens}"
    out, goes_to, odd = os.path.join(folder, "list.md"), f"documentation/{TAG}-{lens}.md", []
    write(out, body)
    if place == "documentation":
        where, keep = f"`{goes_to}`", copy_to(out, os.path.join(top, goes_to))
        if "other_file" in kept:
            odd.append(f"`{goes_to}` is there and isn't this project's list. A yes replaces it.")
    else:
        where, keep = f"your vault (`{vault}`)", f"claudron capture --stdin --json < {shlex.quote(out + '.json')}"
        if kept.get("source") == "vault":
            keep = f'{shlex.join(["claudron", "capture", "--update", kept["path"]])} --body="$(cat {shlex.quote(out)})"'
        else:
            note = {"type": "knowledge", "title": title, "tags": [TAG, lens], "project": project["name"], "body": body}
            write(f"{out}.json", json.dumps(note, indent=2) + "\n")
    show = question(lens, lines, left_out, where, READ_BY[who].format(repository), odd)
    answer = {"next": next_step(given), "show": show, "keep": keep}
    return answer | {"place": place, "readers": who, "left_out": left_out}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("find", "issues", "page"):
        command = commands.add_parser(name)
        command.add_argument("--lens", choices=LENSES, required=True)
        if name == "find":
            command.add_argument("--session", default="", help="this session's own ID, for its working folder")
            command.add_argument("--host", default="claude", help="the host that the ID belongs to")
        else:
            command.add_argument("--folder", required=True, help="the working folder with `findings.json`")
        if name == "issues":
            command.add_argument("--repo", required=True, help="<owner>/<repo>, where the issues go")
        if name == "page":
            command.add_argument("--place", choices=("vault", "documentation"), help="only when a person named one")
    args = parser.parse_args(argv)
    try:
        if args.command == "find":
            answer = find(args.lens)
            ready = ready_commands(args.lens, args.session, args.host)
            answer = {"next": next_steps(answer), "commands": ready} | answer
        elif args.command == "issues":
            answer = issues(args.lens, args.folder, args.repo)
        else:
            answer = page(args.lens, args.folder, args.place)
    except Refused as why:
        print(json.dumps({"error": str(why)}))
        return 1
    print(json.dumps(answer, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
