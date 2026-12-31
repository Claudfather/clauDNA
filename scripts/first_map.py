#!/usr/bin/env python3
"""The project's first map: which kept page is this project's, and what changed since.

`/claudna:audit system` writes the page; it and `/claudna:recall` run
`first_map.py find [--vault ROOT]` in the project. It prints one JSON object,
reads git and the kept page, and writes nothing.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata

PAGE = "documentation/first-map.md"
TAG = "first-map"
SET_ASIDE = {"stale", "superseded", "completed", "archived"}
FOLDERS_NAMED = 5
PAGE_LINES = 80
TOP = "the top folder"
READ_AT = re.compile(r"^Read at commit `?([0-9a-f]{64}|[0-9a-f]{40})`? on (\d{4}-\d{2}-\d{2})\b.*$", re.M)
REPOSITORY = re.compile(r"^Repository: `?(.+?)`?[ \t]*$", re.M)
SAFE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")


def git(*args: str, cwd: str | None = None) -> str | None:
    """Git's output, or None when it fails."""
    try:
        done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, errors="replace")
    except OSError:
        return None
    return done.stdout if done.returncode == 0 else None


def shown(text: str) -> str:
    """Text without characters that show nothing."""
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf"))


def one_line(text: str) -> str:
    """A name or a target on one line: a line break or a tab in it becomes a space."""
    return shown(" ".join(text.splitlines()).replace("\t", " "))


def address_path(url: str) -> str | None:
    """The path part of a remote's address, without a user, a password or `.git`."""
    url = url.strip()
    if "://" in url:
        scheme, rest = url.split("://", 1)
        path = rest.split("/", 1)[1] if "/" in rest and scheme != "file" else ""
    elif re.match(r"[^/]+:", url):
        path = url.split(":", 1)[1]
    else:
        path = ""
    path = re.split(r"[?#]", path)[0].strip("/")
    return path.removesuffix(".git") or None


def this_project() -> tuple[str | None, dict]:
    top = git("rev-parse", "--show-toplevel")
    top = top.strip() if top else None
    url = (git("remote", "get-url", "origin", cwd=top) or "").strip() if top else ""
    last = re.split(r"[/:]", url.rstrip("/"))[-1].removesuffix(".git") if url else ""
    name = last or os.path.basename(top or os.getcwd())
    head = git("rev-parse", "--verify", "-q", "HEAD", cwd=top) if top else None
    ask = ("--no-optional-locks", "status", "--porcelain", "--", ".", f":(exclude){PAGE}")
    status = git(*ask, cwd=top) if top else None
    return top, {
        "name": name if SAFE_NAME.fullmatch(name) else None,
        "repository": address_path(url) if url else None,
        "head": head.strip() if head else None,
        "uncommitted": len((status or "").splitlines()),
    }


def parse(text: str) -> dict | None:
    """The newest map in a note: from the last "Read at commit" line to the end."""
    marks = list(READ_AT.finditer(text))
    if not marks:
        return None
    mark = marks[-1]
    lines = shown(text[mark.start() :]).strip().splitlines()
    if len(lines) > PAGE_LINES:
        lines = lines[:PAGE_LINES] + [f"({len(lines) - PAGE_LINES} more lines in the file)"]
    page = "\n".join(lines)
    repository = REPOSITORY.search(page)
    return {"commit": mark[1], "date": mark[2], "repository": repository[1] if repository else None, "page": page}


def since(commit: str, top: str) -> tuple[bool, str]:
    """Whether the commit is in this copy, and the line about what was committed since."""
    if git("cat-file", "-e", f"{commit}^{{commit}}", cwd=top) is None:
        return False, f"since then: can't tell, commit {commit[:7]} isn't in this copy"
    out = git("diff", "--name-only", "-z", commit, "HEAD", "--", cwd=top)
    if out is None:
        return True, "since then: can't tell, git could not compare"
    names = [n for n in out.split("\0") if n and n != PAGE]
    if not names:
        return True, "since then: nothing committed"
    folders: dict[str, int] = {}
    for name in names:
        folder = one_line(name.split("/", 1)[0]) if "/" in name else TOP
        folders[folder] = folders.get(folder, 0) + 1
    ranked = sorted(folders, key=lambda f: (f == TOP, -folders[f], f))
    listed = ", ".join(ranked[:FOLDERS_NAMED])
    more = len(ranked) - FOLDERS_NAMED
    if more > 0:
        listed += f" and {more} more folder{'s' if more > 1 else ''}"
    return True, f"since then: {len(names)} file{'s' if len(names) > 1 else ''} changed in {listed}"


def this_projects(page: dict | None, top: str, project: dict) -> dict | None:
    """The page with its `since` line, or None when it isn't this project's."""
    if page is None:
        return None
    here, line = since(page["commit"], top)
    theirs, ours = page["repository"], project["repository"]
    if ours and theirs and theirs != "no origin":
        same = theirs.lower() == ours.lower()
    else:
        same = here
    if not same:
        return None
    return {"commit": page["commit"], "date": page["date"], "commit_here": here, "since": line, "page": page["page"]}


def read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read(2_000_000)
    except OSError:
        return ""


def in_documentation(top: str, page: str = PAGE) -> tuple[str, dict | None]:
    """The text of the page in the repository, or the link that stands in its place."""
    for part in (os.path.dirname(page), page):
        path = os.path.join(top, part)
        if os.path.islink(path):
            return "", {"path": part, "points_to": one_line(os.readlink(path))}
    path = os.path.join(top, page)
    return (read(path) if os.path.isfile(path) else ""), None


def in_vault(root: str, name: str, tag: str = TAG) -> list[tuple[str, str]] | None:
    """(path, text) of this project's notes with the tag; None if the search failed."""
    command = ["claudron", "--vault", root, "lookup", tag, "--project", name]
    command += ["--include-expired", "--limit", "1000", "--json"]
    try:
        done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=60)
        results = json.loads(done.stdout)["data"]["results"] if done.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        results = None
    if results is None:
        return None
    base = os.path.realpath(root) + os.sep
    notes = []
    for result in results:
        if result.get("tier") != f"project:{name}" or tag not in (result.get("tags") or []):
            continue
        path = os.path.realpath(os.path.join(root, str(result.get("path", ""))))
        if not path.startswith(base):
            continue
        text = read(path)
        head = text.split("\n---", 1)[0] if text.startswith("---") else ""
        status = re.search(r"^status:[ \t]*[\"']?(\w+)", head, re.M)
        if not (status and status[1] in SET_ASIDE):
            notes.append((result["path"], text))
    return notes


def find(vault: str | None) -> dict:
    top, project = this_project()
    answer: dict = {"found": False, "project": project}
    if not top or not project["head"]:
        return answer
    text, link = in_documentation(top)
    if link:
        answer["link"] = link
    page = this_projects(parse(text), top, project)
    if page:
        return answer | {"found": True, "source": "documentation", "path": PAGE} | page
    if not link and os.path.isfile(os.path.join(top, PAGE)):
        answer["other_file"] = PAGE
    if vault and project["name"]:
        notes = in_vault(vault, project["name"])
        if notes is None:
            answer["vault_error"] = "the vault could not be searched"
            return answer
        pages = [(path, this_projects(parse(text), top, project)) for path, text in notes]
        pages = [(path, page) for path, page in pages if page]
        if pages:
            path, page = max(pages, key=lambda item: item[1]["date"])
            return answer | {"found": True, "source": "vault", "path": path} | page
    return answer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["find"])
    parser.add_argument("--vault", help="the vault's folder, when there is one")
    args = parser.parse_args(argv)
    print(json.dumps(find(args.vault), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
