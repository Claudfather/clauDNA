#!/usr/bin/env python3
"""Why is this line like this? The parts of the answer that need no judgement.

`/claudna:recall --why <path>:<line>` runs these in the project:

    why_line.py place [--vault ROOT] -- '<path>:<line>'   the place, and the kept note that fits it
    why_line.py history -- '<path>:<line>'                the commits that changed the line
    why_line.py pull <commit>                             the pull request behind one commit

Each prints one JSON object. It reads git, the kept notes and GitHub, and writes nothing.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import time

sys.dont_write_bytecode = True

from check_provenance import _gh_env  # noqa: E402
from first_map import git, in_vault, one_line, shown, this_project  # noqa: E402

TAG = "why"
COMMITS = 3
AROUND = 3
SECONDS = 60  # for all looks at a line's history together
LINE_LENGTH = 200
MESSAGE_LENGTH = 2000
STARTED = time.monotonic()
FORM = "Give one place as path:line, such as src/billing/tax.py:40."
COMMIT = r"[0-9a-f]{64}|[0-9a-f]{40}"
BLAMED = re.compile(rf"({COMMIT}) (\d+) (\d+)(?: \d+)?")
KEPT_LINE = re.compile(rf"^Line from: `?({COMMIT})`?, line (\d+) of `?(.+?)`?[ \t]*$", re.M)
HEADING = re.compile(r"^#{1,6} .*\n?", re.M)
SIGNED = re.compile(r"^[ \t]*[a-z][a-z-]*-by:.*\n?", re.M | re.I)
QUESTION = """query($owner:String!,$name:String!,$commit:GitObjectID!){
  repository(owner:$owner,name:$name){nameWithOwner isFork parent{nameWithOwner}
    object(oid:$commit){... on Commit{associatedPullRequests(first:5){nodes{
      number mergedAt author{login}
      closingIssuesReferences(first:1){nodes{number createdAt author{login} repository{nameWithOwner}}}}}}}}}"""


class Stop(Exception):
    """The one plain sentence that is the whole answer."""


class Unread(Exception):
    """What Git did when it gave no answer about a line's history."""


def cut(text: str, length: int) -> str:
    return text if len(text) <= length else text[:length].rstrip() + " (cut here)"


def the_place(typed: str) -> tuple[str, dict]:
    """The top folder and the place in it, or a sentence that says why there is none."""
    match = re.fullmatch(r"(.+):0*([1-9][0-9]{0,8})", typed, re.S)
    if not match:
        raise Stop(FORM)
    path, line, name = match[1], int(match[2]), one_line(match[1])
    top = git("rev-parse", "--show-toplevel")
    if not top:
        raise Stop("Git finds no repository here.")
    top = os.path.realpath(top[:-1])
    if git("rev-parse", "--verify", "-q", "HEAD", cwd=top) is None:
        raise Stop("Nothing is committed here yet.")
    folder, last = os.path.split(os.path.abspath(path))
    full = os.path.join(os.path.realpath(folder), last)
    if not full.startswith(os.path.join(top, "")):
        raise Stop(f"{name} is outside this project.")
    if os.path.islink(full):
        raise Stop(f"{name} is a link: ask for the file it points to.")
    if os.path.isdir(full):
        raise Stop(f"{name} is a folder.")
    if not os.path.isfile(full):
        raise Stop(f"There is no file {name} here.")
    path = os.path.relpath(full, top).replace(os.sep, "/")
    if git("--literal-pathspecs", "ls-files", "-z", "--", path, cwd=top) != path + "\0":
        raise Stop(f"Git doesn't know {name}: it was never committed here.")
    with open(full, "rb") as handle:
        lines = handle.read().split(b"\n")
    count = len(lines) - (lines[-1] == b"")
    if line > count:
        raise Stop(f"{name} has only {count} line{'' if count == 1 else 's'}.")
    text = cut(one_line(lines[line - 1].decode(errors="replace")), LINE_LENGTH)
    return top, {"path": path, "line": line, "file": full, "text": text}


def unquoted(name: str) -> str:
    """A file name as it is: git quotes one that holds a quote, a backslash or a control character."""
    if not name.startswith('"'):
        return name
    return name[1:-1].encode().decode("unicode_escape").encode("latin-1", "replace").decode(errors="replace")


def blame(top: str, path: str, line: int, revision: str = "", past: str = "") -> dict:
    """Where the line stood in the commit that last changed more than its form.

    The lines around go with it: git follows a block into another file, and a
    single line hardly ever. With `past`, that commit is stepped over.
    """
    command = ["git", "-c", "core.quotePath=false", "blame", "--line-porcelain", "-w", "-M", "-C"]
    command += ["-L", f"{max(1, line - AROUND)},{line + AROUND}"]
    command += [f"--ignore-rev={past}"] if past else []
    command += [revision] if revision else []
    env = os.environ | {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}  # What isn't here isn't loaded.
    left = max(0.0, STARTED + SECONDS - time.monotonic())
    try:
        done = subprocess.run([*command, "--", path], cwd=top, env=env, capture_output=True, timeout=left)
    except subprocess.TimeoutExpired:
        raise Unread("took too long to read") from None
    if done.returncode:
        raise Unread("could not read")
    head, about = None, {}
    # Split at line feeds only: whatever else the code holds stays inside its line.
    for text in done.stdout.decode(errors="replace").split("\n"):
        if head is None:
            head, about = BLAMED.fullmatch(text), {}
        elif not text.startswith("\t"):
            key, _, value = text.partition(" ")
            about[key] = value
        elif int(head[3]) != line:
            head = None
        else:
            return {
                "commit": head[1],
                "path": unquoted(about["filename"]),
                "line": int(head[2]),
                "text": cut(one_line(text[1:]), LINE_LENGTH),
                "edge": "boundary" in about,
            }
    raise Unread("could not read")


def walk(top: str, spot: dict, most: int = COMMITS) -> tuple[list[dict], bool | str]:
    """The commits that changed the line, newest first, and whether there are older ones.

    Where Git can't read that far, a sentence says so instead.
    """
    found: list[dict] = []
    try:
        while len(found) < most:
            found.append(spot)
            commit = spot["commit"]
            older = blame(top, spot["path"], spot["line"], commit, past=commit)
            if older["commit"] == commit:
                return found, False
            spot = blame(top, older["path"], older["line"], older["commit"])
    except Unread as did:
        return found, f"Git {did} what came before."
    return found, True


def origin(top: str, place: dict) -> dict:
    try:
        spot = blame(top, place["path"], place["line"])
    except Unread as did:
        raise Stop(f"Git {did} this line's history.") from None
    if not spot["commit"].strip("0"):
        raise Stop(f"Line {place['line']} of {one_line(place['path'])} isn't committed yet, so nothing says why.")
    return spot


def told(top: str, commit: str) -> tuple[str, str]:
    """A commit's day and its text, without the lines that name people."""
    form = "--format=%as%x00%B"
    out = git("log", "-1", "--no-show-signature", "--encoding=UTF-8", form, commit, "--", cwd=top) or "\0"
    day, _, text = out.partition("\0")
    return day, cut(shown(SIGNED.sub("", text)).strip(), MESSAGE_LENGTH)


def entries(text: str) -> list[tuple[tuple[str, int, str], str]]:
    """The reasons in a kept note: each one's line, and its words down to "Line from"."""
    header = text.find("\n---", 3) if text.startswith("---") else -1
    found, start = [], header + 4 if header > 0 else 0
    for match in KEPT_LINE.finditer(text):
        words = HEADING.sub("", text[start : match.end()]).strip()
        found.append(((match[1], int(match[2]), match[3]), shown(words)[-MESSAGE_LENGTH:]))
        start = match.end()
    return found


def kept(top: str, spot: dict, notes: list[tuple[str, str]]) -> dict | None:
    """The kept reason for this line, or for what stood there before it changed."""
    reasons = [(line, path, words) for path, text in notes for line, words in entries(text)]
    if not reasons:
        return None
    commits, _ = walk(top, spot)
    for step, commit in enumerate(commits):
        fits = [r for r in reasons if r[0] == (commit["commit"], commit["line"], commit["path"])]
        if fits:
            answer = {"state": "changed" if step else "answers", "path": fits[-1][1], "entry": fits[-1][2]}
            if step:
                newest = commits[0]["commit"]
                answer["changed_in"] = {"commit": newest, "date": told(top, newest)[0]}
            return answer
    return None


def look_at_place(typed: str, vault: str | None) -> dict:
    top, place = the_place(typed)
    spot = origin(top, place)
    _, project = this_project()
    answer = {"place": place, "project": project["name"], "kept": None}
    if vault and project["name"]:
        notes = in_vault(vault, project["name"], TAG)
        if notes is None:
            return answer | {"vault_error": "the vault could not be searched"}
        answer["kept"] = kept(top, spot, notes)
    return answer


def history(typed: str) -> dict:
    top, place = the_place(typed)
    commits, goes_on = walk(top, origin(top, place))
    _, project = this_project()
    answer: dict = {"place": place, "commits": [], "goes_on": goes_on, "cut_off": None, "note": None}
    shallow = (git("rev-parse", "--is-shallow-repository", cwd=top) or "").strip() == "true"
    for spot in commits:
        day, message = told(top, spot["commit"])
        if spot.pop("edge") and shallow:
            # Everything older is put on this commit, so it doesn't say who changed the line.
            answer["cut_off"] = {"commit": spot["commit"], "date": day}
            break
        answer["commits"].append(spot | {"date": day, "message": message})
    first = answer["commits"][0] if answer["commits"] else None
    if first and all(one_line(path) == path for path in (place["path"], first["path"])):
        answer["note"] = {
            "title": f"Why: {one_line(place['path'])}",
            "lines": f"Repository: {project['repository'] or 'no origin'}\n"
            f"Read at commit {project['head']} on {datetime.date.today().isoformat()}\n"
            f"Line from: {first['commit']}, line {first['line']} of {first['path']}",
        }
    return answer


def pull(commit: str) -> dict:
    """The pull request that brought the commit and the first issue it closes, without their titles."""
    command = ["gh", "api", "graphql", "-F", "owner={owner}", "-F", "name={repo}"]
    command += ["-f", f"commit={commit}", "-f", f"query={QUESTION}"]
    try:
        done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=20, env=_gh_env())
        if done.returncode == 4:
            return {"looked": False, "why": "gh is not signed in"}
        if done.returncode == 0:
            return behind(json.loads(done.stdout)["data"]["repository"])
    except FileNotFoundError:
        return {"looked": False, "why": "no gh here"}
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, AttributeError):
        pass  # No answer, or one of another form.
    return {"looked": False, "why": "GitHub gave no answer"}


def behind(repository: dict) -> dict:
    """What GitHub's answer says about the commit."""
    name = repository["nameWithOwner"]
    if not repository["object"]:
        return {"looked": False, "why": "GitHub doesn't know this commit, it may not be pushed"}
    answer: dict = {"looked": True, "repository": name, "pull_request": None}
    pulls = repository["object"]["associatedPullRequests"]["nodes"]
    if not pulls:
        return answer | ({"fork_of": repository["parent"]["nameWithOwner"]} if repository["parent"] else {})
    chosen = next((p for p in pulls if p["mergedAt"]), pulls[0])
    answer["pull_request"] = {
        "number": chosen["number"],
        "login": (chosen["author"] or {}).get("login"),
        "merged": (chosen["mergedAt"] or "")[:10] or None,
    }
    for issue in chosen["closingIssuesReferences"]["nodes"]:
        where = issue["repository"]["nameWithOwner"]
        answer["issue"] = {
            "number": issue["number"],
            "login": (issue["author"] or {}).get("login"),
            "opened": issue["createdAt"][:10],
        } | ({"repository": where} if where != name else {})
    return answer


def full_commit(text: str) -> str:
    if not re.fullmatch(COMMIT, text):
        raise argparse.ArgumentTypeError("give the full commit id")
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    place = commands.add_parser("place")
    place.add_argument("--vault", help="the vault's folder, when there is one")
    place.add_argument("place")
    commands.add_parser("history").add_argument("place")
    commands.add_parser("pull").add_argument("commit", type=full_commit)
    args = parser.parse_args(argv)
    try:
        if args.command == "place":
            answer = look_at_place(args.place, args.vault)
        elif args.command == "history":
            answer = history(args.place)
        else:
            answer = pull(args.commit)
    except Stop as sentence:
        answer = {"stop": str(sentence)}
    print(json.dumps(answer, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
