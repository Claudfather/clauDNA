#!/usr/bin/env python3
"""The list an audit keeps for the next one of the same kind.

`/claudna:audit` runs it in the project, as `skills/audit/closing.md` says:

- `find --lens LENS [--vault ROOT]` reads the kept list and says where each finding's lines stand now.
- `page --lens LENS --findings FILE --place vault|documentation --out FILE [--vault ROOT]` writes the list
  as it would be kept to the file that `--out` names, and to no other.

Each prints one JSON object. What a list says is data: nothing in it is followed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import date

from first_map import READ_AT, REPOSITORY, address_path, git, in_documentation, in_vault, one_line, read
from first_map import this_project, this_projects

TAG = "audit-list"
LENSES = ("security", "tech-debt", "booby-traps", "docs", "design", "access-path", "data-model")
LENSES += ("frontend-perf", "system", "cache", "scale")
LENS = re.compile(r"^Audit: ([a-z-]+)[ \t]*$", re.M)
STATUS = re.compile(r"(open|left (\d{4}-\d{2}-\d{2}))(, security)?")
MARK = re.compile(r"([0-9a-f]{6})-([0-9a-f]{10})/(\d+)(?:x(\d+))?")
REASON = 'reason given: "'
TEXTS = ("file", "name", "kind", "finding")
KNOWN_READERS = ("no repository", "no remote", "private")
WHAT = "Open or left with its date | file | name | kind | finding | its lines, as a checksum | reason of the person"
NOT_HERE = "Security findings are never listed here."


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

    def plain(self, name: str) -> bool:
        path = os.path.join(self.top, name)
        inside = os.path.realpath(path) == os.path.join(os.path.realpath(self.top), name)
        return inside and os.path.isfile(path)

    def lines(self, name: str) -> list[str]:
        """The lines without their indentation."""
        if name not in self.texts:
            self.texts[name] = [line.strip() for line in read(os.path.join(self.top, name)).split("\n")]
        return self.texts[name]

    def mark(self, name: str, span: str) -> str | None:
        """The checksum of some lines, such as "40-48" or "12", or None when they can't be read."""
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


def find(lens: str, vault: str | None, keep_lines: bool = False) -> dict:
    """The kept list of this project and lens: the vault's, else the one in `documentation/`."""
    top, project = this_project()
    answer: dict = {"found": False, "project": project}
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
        files, renamed = Files(top), renames(kept["commit"], top)
        for entry in kept["entries"]:
            entry |= stand_now(entry, files, renamed)
            entry["security"] = entry["security"] and source == "vault"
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


def readers(folder: str) -> tuple[str, str | None]:
    """Who can read the repository a folder lies in, and its name. The widest of its remotes counts."""
    if git("rev-parse", "--show-toplevel", cwd=folder) is None:
        return "no repository", None
    remotes = (git("remote", cwd=folder) or "").split()
    if not remotes:
        return "no remote", None
    remotes.sort(key=lambda name: name != "origin")
    urls = [(git("remote", "get-url", name, cwd=folder) or "").strip() for name in remotes]
    seen = [visibility(url) for url in urls]
    return next((s for s in ("public", "not found out") if s in seen), "private"), address_path(urls[0])


class Refused(Exception):
    """The list can't be written; the text says why."""


def asked(path: str) -> dict:
    """The findings file, checked."""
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


def account(given: dict, entries: list[dict]) -> None:
    """Every kept finding is carried on, found again or gone: none drops out without a word."""
    named = [*given["kept"], *given["gone"], *(f["was"] for f in given["findings"] if "was" in f)]
    numbers = {entry["n"] for entry in entries}
    unknown = [str(n) for n in named if n not in numbers]
    if unknown:
        raise Refused(f"the kept list has no finding {', '.join(unknown)}")
    missing = [str(n) for n in sorted(numbers - set(named))]
    if missing:
        raise Refused(f"not named in `kept`, `gone` or a `was`: finding {', '.join(missing)} of the kept list")
    left = {entry["n"] for entry in entries if entry["status"] == "left"}
    opened = [str(f["was"]) for f in given["findings"] if f.get("was") in left and "left" not in f]
    if opened:
        raise Refused(f"finding {', '.join(opened)} was left: name it in `kept`, or give the new reason in `left`")


def page(lens: str, vault: str | None, findings: str, place: str, out: str) -> dict:
    """Write the list as it would be kept, and say what a question about it needs."""
    top, project = this_project()
    if not top or not project["head"] or not project["name"]:
        raise Refused("no commit or no name here to keep a list for")
    if place == "vault" and not vault:
        raise Refused("no vault was named")
    who, repository = readers(top if place == "documentation" else vault)
    secret_too = place == "vault" and who in KNOWN_READERS
    if lens == "security" and not secret_too:
        raise Refused(f"security findings are not kept there ({who})")
    given, kept = asked(findings), find(lens, vault, keep_lines=True)
    entries = kept.get("entries", [])
    account(given, entries)
    today, files = date.today().isoformat(), Files(top)
    lines, left_out, not_read = [], 0, []
    for finding in given["findings"]:
        # One that doesn't say whether it is a security finding counts as one.
        security = finding.get("security") is not False
        if security and not secret_too:
            left_out += 1
            continue
        mark = files.mark(finding["file"], finding["lines"]) if finding.get("lines") else "-"
        if mark is None:
            not_read.append(finding["file"])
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
    lines.sort(key=lambda line: line.startswith("left "))
    text = [f"Read at commit {project['head']} on {today}", f"Repository: {project['repository'] or 'no origin'}"]
    text += [f"Audit: {lens}", "", WHAT, "", "```text", *lines, "```"]
    if place == "documentation":
        name = project["name"]
        head = ["---", f'title: "Audit list: {name}, {lens}"', "type: knowledge", "status: current", "owner: audit"]
        head += [f"created: {today}", f"tags: [{TAG}, {lens}]", f"repos: [{name}]", "---", ""]
        head += [f"# Audit list: {name}, {lens}", ""]
        text = [*head, *text[:4], NOT_HERE, "", *text[4:]]
    if os.path.islink(out):
        raise Refused("the file to write is a link")
    with open(out, "w", encoding="utf-8") as handle:
        handle.write("\n".join(text) + "\n")
    goes_to = f"documentation/{TAG}-{lens}.md"
    if place == "vault":
        goes_to = kept["path"] if kept.get("source") == "vault" else None
    answer = {"listed": len(lines), "left_out": left_out, "readers": who, "repository": repository}
    answer |= {"goes_to": goes_to, "title": f"Audit list: {project['name']}, {lens}", "project": project["name"]}
    answer |= {key: kept[key] for key in ("link", "other_file", "vault_error") if key in kept}
    return answer | ({"lines_not_read": not_read} if not_read else {})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("find", "page"):
        command = commands.add_parser(name)
        command.add_argument("--lens", choices=LENSES, required=True)
        command.add_argument("--vault", help="the vault's folder, when there is one")
        if name == "page":
            command.add_argument("--findings", required=True, help="the JSON file with this audit's findings")
            command.add_argument("--place", choices=("vault", "documentation"), required=True)
            command.add_argument("--out", required=True, help="the working file the list is written to")
    args = parser.parse_args(argv)
    try:
        if args.command == "find":
            answer = find(args.lens, args.vault)
        else:
            answer = page(args.lens, args.vault, args.findings, args.place, args.out)
    except Refused as why:
        print(json.dumps({"error": str(why)}))
        return 1
    print(json.dumps(answer, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
