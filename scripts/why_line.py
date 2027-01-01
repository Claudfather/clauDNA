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
from first_map import SAFE_NAME, address_path, in_vault, one_line, shown  # noqa: E402

TAG = "why"
COMMITS = 3
AROUND = 3
SECONDS = 60  # for all looks at a line's history together
OTHER_SECONDS = 20  # for all other questions to Git together
LINE_LENGTH = 200
MESSAGE_LENGTH = 2000
FORM = "Give one place as path:line, such as src/billing/tax.py:40."
COMMIT = r"[0-9a-f]{64}|[0-9a-f]{40}"
BLAMED = re.compile(rf"({COMMIT}) (\d+) (\d+)(?: \d+)?")
KEPT_LINE = re.compile(rf"^Line from: `?({COMMIT})`?, line (\d+) of `?(.+?)`?[ \t]*$", re.M)
LABEL = re.compile(r"[ \t]*(Says|Repository|Read at commit|Line from)\b")
HEADING = re.compile(r"^#{1,6} .*\n?", re.M)
SIGNED = re.compile(r"^[ \t]*[a-z][a-z-]*-by:.*\n?", re.M | re.I)
spent = {"history": 0.0, "other": 0.0}
QUESTION = """query($owner:String!,$name:String!,$commit:GitObjectID!){
  repository(owner:$owner,name:$name){nameWithOwner isFork parent{nameWithOwner}
    object(oid:$commit){... on Commit{associatedPullRequests(first:5){nodes{
      number mergedAt author{login}
      closingIssuesReferences(first:1){nodes{number createdAt author{login} repository{nameWithOwner}}}}}}}}}"""


class Stop(Exception):
    """The one plain sentence that is the whole answer."""


class Unread(Exception):
    """What Git did when it gave no answer."""


def cut(text: str, length: int) -> str:
    return text if len(text) <= length else text[:length].rstrip() + " (cut here)"


def ask(*args: str, cwd: str | None = None, none: int | str | None = None, about: str = "other") -> str | None:
    """Git's output. None for the one failure that is an answer too: this exit code, or these words."""
    # What isn't here isn't loaded, and the words that are looked for come in English.
    env = os.environ | {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "", "LC_ALL": "C"}
    left = (SECONDS if about == "history" else OTHER_SECONDS) - spent[about]
    began = time.monotonic()
    try:
        done = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, timeout=max(0.0, left))
    except subprocess.TimeoutExpired:
        raise Unread("took too long to read") from None
    except OSError:
        raise Unread("could not read") from None
    finally:
        spent[about] += time.monotonic() - began
    if done.returncode == 0:
        return done.stdout.decode(errors="replace")
    if done.returncode == none or (isinstance(none, str) and none in done.stderr.decode(errors="replace")):
        return None
    raise Unread("could not read")


def project(top: str) -> dict:
    """This project's name and address, named as `first_map.this_project` names them."""
    url = (ask("remote", "get-url", "origin", cwd=top, none="No such remote") or "").strip()
    last = re.split(r"[/:]", url.rstrip("/"))[-1].removesuffix(".git") if url else ""
    name = last or os.path.basename(top)
    return {"name": name if SAFE_NAME.fullmatch(name) else None, "repository": address_path(url) if url else None}


def the_place(typed: str) -> tuple[str, dict]:
    """The top folder and the place in it, or a sentence that says why there is none."""
    match = re.fullmatch(r"(.+):0*([1-9][0-9]{0,8})", typed, re.S)
    if not match:
        raise Stop(FORM)
    path, line, name = match[1], int(match[2]), one_line(match[1])
    top = ask("rev-parse", "--show-toplevel", none="not a git repository")
    if not top:
        raise Stop("Git finds no repository here.")
    top = os.path.realpath(top[:-1])
    if ask("rev-parse", "--verify", "-q", "HEAD", cwd=top, none=1) is None:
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
    if ask("--literal-pathspecs", "ls-files", "-z", "--", path, cwd=top) != path + "\0":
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


def blame(top: str, path: str, line: int, revision: str = "", past: str = "", spacing: bool = False) -> dict:
    """Where the line stood in the commit that last changed more than its form.

    The lines around go with it: git follows a block into another file, and a
    single line hardly ever. With `past`, that commit is stepped over. With
    `spacing`, a change of spacing alone counts too.
    """
    command = ["-c", "core.quotePath=false", "blame", "--line-porcelain", "-M", "-C"]
    command += [] if spacing else ["-w"]
    command += ["-L", f"{max(1, line - AROUND)},{line + AROUND}"]
    command += [f"--ignore-rev={past}"] if past else []
    command += [revision] if revision else []
    out = ask(*command, "--", path, cwd=top, about="history") or ""
    head, about = None, {}
    # Split at line feeds only: whatever else the code holds stays inside its line.
    for text in out.split("\n"):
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
                "raw": text[1:],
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


def origin(top: str, place: dict) -> tuple[dict, dict | None]:
    """The commit that last changed the line, and a later one that changed only its spacing.

    The later one's `commit` is None while its change isn't committed.
    """
    path, line = place["path"], place["line"]
    try:
        spot = blame(top, path, line)
        if not spot["commit"].strip("0"):
            raise Stop(f"Line {line} of {one_line(path)} isn't committed yet, so nothing says why.")
        spaced = blame(top, path, line, spacing=True)
        if spaced["commit"] == spot["commit"]:
            return spot, None
        spot = blame(top, spot["path"], spot["line"], spot["commit"])  # with the line as it was then
        if spaced["raw"] == spot["raw"]:
            return spot, None
        if not spaced["commit"].strip("0"):
            return spot, spaced | {"commit": None}
        older = ("merge-base", "--is-ancestor", spot["commit"], spaced["commit"])
        return spot, None if ask(*older, cwd=top, none=1, about="history") is None else spaced
    except Unread as did:
        raise Stop(f"Git {did} this line's history.") from None


def told(top: str, commit: str | None) -> tuple[str | None, str | None]:
    """A commit's day and its text, without the lines that name people; None where Git can't read them."""
    if not commit:
        return None, None
    form = "--format=%as%x00%B"
    try:
        out = ask("log", "-1", "--no-show-signature", "--encoding=UTF-8", form, commit, "--", cwd=top) or ""
    except Unread:
        return None, None
    day, _, text = out.partition("\0")
    return day, cut(shown(SIGNED.sub("", text)).strip(), MESSAGE_LENGTH)


def header(text: str) -> str:
    return text.split("\n---", 1)[0] if text.startswith("---") else ""


def confirmed(text: str) -> bool:
    """What Claudron's lookup calls `trusted`: no draft, and nothing from outside that nobody confirmed."""
    fields = dict(re.findall(r"^(maturity|source_type):[ \t]*[\"']?(\w+)", header(text), re.M))
    maturity, source = (fields.get(key, "").lower() for key in ("maturity", "source_type"))
    return maturity in ("verified", "canonical") or not (maturity == "draft" or source in ("url", "session"))


def block(words: str) -> str:
    """The lines that were kept with "Line from", without what somebody wrote above them."""
    parts = re.split(r"(\n[ \t]*\n)", HEADING.split(words)[-1].strip())
    first = len(parts) - 1
    while first and LABEL.match(parts[first]):
        first -= 2
    return "".join(parts[first:])


def entries(text: str) -> list[tuple[tuple[str, int, str], str]]:
    """The reasons in a kept note: each one's line, and its words down to "Line from"."""
    found, start = [], len(header(text)) + 4 if header(text) else 0
    for match in KEPT_LINE.finditer(text):
        words = block(text[start : match.end()])
        found.append(((match[1], int(match[2]), match[3]), shown(words)[-MESSAGE_LENGTH:]))
        start = match.end()
    return found


def kept(top: str, spot: dict, spaced: dict | None, notes: list[tuple[str, str]]) -> dict:
    """The kept reason for this line, or for what stood there before it changed."""
    reasons = [(line, path, text, words) for path, text in notes for line, words in entries(text)]
    if not reasons:
        return {"kept": None}
    commits, goes_on = walk(top, spot)
    states = [(s["commit"], s["line"], s["path"]) for s in ([spaced] if spaced else []) + commits]
    steps = {states.index(reason[0]): reason for reason in reasons if reason[0] in states}
    if not steps:
        # One may be for a spacing between two states: then its own commit leads to the older one.
        for reason in reasons:
            commit, line, path = reason[0]
            if path not in {state[2] for state in states}:
                continue
            try:
                was = blame(top, path, line, commit)
            except Unread as did:
                goes_on = f"Git {did} what came before."
                continue
            state = (was["commit"], was["line"], was["path"])
            if state in states[1:]:
                steps[states.index(state)] = reason
    if not steps:
        unread = {"older_note": f"{goes_on[:-1]}, so an older note may exist."} if isinstance(goes_on, str) else {}
        return {"kept": None} | unread
    step = min(steps)
    _, path, text, words = steps[step]
    answer = {"state": "changed" if step else "answers", "path": path, "entry": words, "trusted": confirmed(text)}
    if step:
        only = spaced is not None and step == 1
        newest = (spaced if only else spot)["commit"]
        marked = {"spacing_only": True} if only else {}
        answer["changed_in"] = {"commit": newest, "date": told(top, newest)[0]} | marked
    return {"kept": answer}


def note_title(place: dict) -> str:
    return f"Why: {one_line(place['path'])}"


def look_at_place(typed: str, vault: str | None) -> dict:
    top, place = the_place(typed)
    spot, spaced = origin(top, place)
    name = project(top)["name"]
    answer = {"place": place, "project": name, "kept": None, "note_there": None}
    if vault and name:
        notes = in_vault(vault, name, TAG)
        if notes is None:
            return answer | {"vault_error": "the vault could not be searched"}
        titled = re.compile(rf"^(#[ \t]+|title:[ \t]*[\"']?){re.escape(note_title(place))}[\"']?[ \t]*$", re.M)
        for path, text in notes:
            if titled.search(text):
                answer["note_there"] = path
        answer |= kept(top, spot, spaced, notes)
    return answer


def history(typed: str) -> dict:
    top, place = the_place(typed)
    spot, spaced = origin(top, place)
    commits, goes_on = walk(top, spot)
    address = project(top)["repository"]
    head = (ask("rev-parse", "HEAD", cwd=top) or "").strip()
    shallow = (ask("rev-parse", "--is-shallow-repository", cwd=top) or "").strip() == "true"
    answer: dict = {"place": place, "commits": [], "goes_on": goes_on, "cut_off": None, "note": None}
    told_of = []
    for spot in ([spaced] if spaced else []) + commits:
        day, message = told(top, spot["commit"])
        if spot["edge"] and shallow:
            # Everything older is put on this commit, so it doesn't say who changed the line.
            answer["cut_off"] = {"commit": spot["commit"], "date": day}
            break
        told_of.append(spot)
        about = {"commit": spot["commit"], "path": one_line(spot["path"]), "line": spot["line"], "text": spot["text"]}
        marked = {"spacing_only": True} if spot is spaced else {}
        answer["commits"].append(about | {"date": day, "message": message} | marked)
    first = told_of[0] if told_of else None
    if first and first["commit"] and all(one_line(path) == path for path in (place["path"], first["path"])):
        answer["note"] = {
            "title": note_title(place),
            "lines": f"Repository: {address or 'no origin'}\n"
            f"Read at commit {head} on {datetime.date.today().isoformat()}\n"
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
    except Unread as did:
        answer = {"stop": f"Git {did} this repository."}
    print(json.dumps(answer, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
