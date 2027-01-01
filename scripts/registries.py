"""What the public registries say about a package: its versions, and whether the registry marks one as withdrawn.

Only the hosts in `HOSTS` are ever asked, over https, and of those only the ones that the caller allows. No address
comes out of a project's file, no login is sent, and a redirect to any other address isn't followed. Every wait has
a limit. Of an answer only versions, days and marks are kept; no text by a package's author comes through.
"""

from __future__ import annotations

import http.client
import json
import queue
import re
import ssl
import threading
import time
import zlib
from urllib import error, parse, request

HOSTS = {
    "npm": "registry.npmjs.org",
    "pypi": "pypi.org",
    "crates.io": "index.crates.io",
    "go": "proxy.golang.org",
    "end": "endoflife.date",
}
SILENT, CALL, WHOLE = 10, 30, 60  # seconds: without a byte, for one call, for all of them
LARGEST = 50_000_000  # bytes of one answer, unpacked
AT_ONCE, GIVEN_UP = 8, 3  # calls at a time; failures after which a host that never answered is left alone
VERSION = re.compile(r"v?[0-9]+[0-9A-Za-z]*(?:[-+._][0-9A-Za-z]+)*")
DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
NO_ANSWER, UNKNOWN, NOT_ASKED = "gave no answer", "has no such package", "wasn't asked"
TOO_LARGE, NOT_READ = "gave an answer that is too large", "gave an answer that can't be read"
SENT_ON, CERTIFICATE = "sent the question on to another address", "has a certificate that this Python doesn't accept"


class NoAnswer(Exception):
    """Why a registry didn't say anything, as the end of a sentence that begins with its name."""


class SameHosts(request.HTTPRedirectHandler):
    def __init__(self, hosts: tuple[str, ...]):
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = parse.urlsplit(newurl)
        if target.scheme != "https" or target.netloc not in self.hosts:
            raise NoAnswer(SENT_ON)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Asker:
    def __init__(self, hosts: tuple[str, ...]):
        self.hosts = tuple(host for host in HOSTS.values() if host in hosts)
        self.until = time.monotonic() + WHOLE
        self.answered: set[str] = set()
        self.failed = dict.fromkeys(self.hosts, 0)
        # Only these: no handler for http, for a password or for cookies. The proxy is the one of the environment.
        self.opener = request.OpenerDirector()
        for handler in (
            request.ProxyHandler(),
            request.HTTPSHandler(context=ssl.create_default_context()),
            request.HTTPErrorProcessor(),
            request.HTTPDefaultErrorHandler(),
            SameHosts(self.hosts),
        ):
            self.opener.add_handler(handler)

    def get(self, host: str, path: str, accept: str = "*/*") -> str:
        if host not in self.hosts:
            raise NoAnswer(NOT_ASKED)
        if self.failed[host] >= GIVEN_UP and host not in self.answered:
            raise NoAnswer(NO_ANSWER)
        headers = {"User-Agent": "package-check", "Accept": accept, "Accept-Encoding": "gzip"}
        try:
            body = self.body(request.Request(f"https://{host}{path}", headers=headers))
        except error.HTTPError as answer:
            if answer.code in (404, 410):
                self.answered.add(host)
                raise NoAnswer(UNKNOWN) from None
            self.failed[host] += 1
            raise NoAnswer(NO_ANSWER) from None
        except (OSError, ValueError, zlib.error, http.client.HTTPException) as problem:
            self.failed[host] += 1
            refused = isinstance(getattr(problem, "reason", problem), ssl.SSLCertVerificationError)
            raise NoAnswer(CERTIFICATE if refused else NO_ANSWER) from None
        self.answered.add(host)
        return body.decode("utf-8", "replace")

    def body(self, asked: request.Request) -> bytes:
        until = min(self.until, time.monotonic() + CALL)
        whole = bytearray()
        with self.opener.open(asked, timeout=min(SILENT, max(0.1, until - time.monotonic()))) as answer:
            unpack = zlib.decompressobj(31) if answer.headers.get("Content-Encoding") == "gzip" else None
            while True:
                part = answer.read1(65536)
                if not part:
                    if answer.length or (unpack and not unpack.eof):
                        raise http.client.IncompleteRead(b"")
                    return bytes(whole)
                whole += unpack.decompress(part, LARGEST + 1 - len(whole)) if unpack else part
                if len(whole) > LARGEST:
                    raise NoAnswer(TOO_LARGE)
                if time.monotonic() > until:
                    raise TimeoutError


def in_form(versions: list) -> list[str]:
    return [one for one in versions if isinstance(one, str) and len(one) <= 64 and VERSION.fullmatch(one)]


def npm(asker: Asker, name: str) -> dict:
    short = "application/vnd.npm.install-v1+json"
    answer = json.loads(asker.get(HOSTS["npm"], "/" + parse.quote(name, safe="@"), short))
    rows, newest = answer["versions"], in_form([answer.get("dist-tags", {}).get("latest")])
    marked = {one: "deprecated" for one in in_form(list(rows)) if rows[one].get("deprecated")}
    return {"versions": in_form(list(rows)), "marked": marked, "newest": newest[0] if newest else None}


def pypi(asker: Asker, name: str) -> dict:
    answer = json.loads(asker.get(HOSTS["pypi"], f"/simple/{name}/", "application/vnd.pypi.simple.v1+json"))
    there: dict[str, bool] = {}  # whether a version has a file that isn't withdrawn
    for row in answer["files"]:
        wheel = row["filename"].endswith(".whl")
        found = re.fullmatch(r"[^-]+-([^-]+)-.*" if wheel else r".+-([^-]+)\.(?:tar\.\w+|zip|tgz)", row["filename"])
        if found and in_form([found[1]]):
            there[bare(found[1])] = there.get(bare(found[1]), False) or not row.get("yanked")
    versions = in_form(answer["versions"])
    status = answer.get("project-status", {}).get("status")
    return {
        "versions": versions,
        "marked": {one: "withdrawn" for one in versions if not there.get(bare(one), True)},
        "project": status if status in ("archived", "deprecated", "quarantined") else None,
    }


def bare(version: str) -> str:
    """One spelling for the versions that PyPI takes as the same: `1.0` and `1.0.0`."""
    return re.sub(r"(?:\.0)+$", "", version.lower())


def crates(asker: Asker, name: str) -> dict:
    low = name.lower()
    place = {1: "1", 2: "2", 3: f"3/{low[0]}"}.get(len(low), f"{low[:2]}/{low[2:4]}")
    rows = [json.loads(line) for line in asker.get(HOSTS["crates.io"], f"/{place}/{low}").splitlines() if line]
    versions = in_form([row["vers"] for row in rows])
    return {"versions": versions, "marked": {row["vers"]: "withdrawn" for row in rows if row["yanked"]}}


def go(asker: Asker, module: str) -> dict:
    """A later first number has a path of its own in Go, so the next ones are asked for until one isn't there."""

    def listed(path: str) -> list[str]:
        place = re.sub(r"[A-Z]", lambda letter: "!" + letter[0].lower(), path)
        return in_form(asker.get(HOSTS["go"], f"/{place}/@v/list").split())

    versions = listed(module)
    path, mark, number = re.fullmatch(r"(.*?)(?:([./]v)([0-9]+))?", module).groups()
    first = max([int(number or 1), *(int(re.match(r"v?([0-9]+)", one)[1]) for one in versions)])
    for later in range(first + 1, first + 100):
        try:
            versions += listed(f"{path}{mark or '/v'}{later}")
        except NoAnswer as none:
            if str(none) != UNKNOWN:
                raise
            break
    return {"versions": versions, "marked": {}}


def end(asker: Asker, product: str) -> dict:
    """The release lines of a product and whether each has ended, as endoflife.date lists them."""
    lines = []
    for row in json.loads(asker.get(HOSTS["end"], f"/api/v1/products/{product}"))["result"]["releases"]:
        on = row.get("eolFrom")
        on = on if isinstance(on, str) and DAY.fullmatch(on) else None
        if in_form([row["name"]]):
            ended = row.get("isEol")
            lines.append({"name": row["name"], "ended": ended if isinstance(ended, bool) else None, "on": on})
    return {"lines": lines}


READERS = {"npm": npm, "pypi": pypi, "crates.io": crates, "go": go, "end": end}


def ask(wanted: list[tuple[str, str]], hosts: tuple[str, ...]) -> dict[tuple[str, str], dict | str]:
    """What is said about each `(registry, name)`: an answer, or why there is none. Names must be in form."""
    asker, left = Asker(hosts), queue.SimpleQueue()
    told: dict[tuple[str, str], dict | str] = {}
    for one in wanted:
        left.put(one)

    def work() -> None:
        while True:
            try:
                where, name = left.get_nowait()
            except queue.Empty:
                return
            try:
                told[where, name] = READERS[where](asker, name)
            except NoAnswer as none:
                told[where, name] = str(none)
            except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                told[where, name] = NOT_READ

    # Threads of our own, left behind at the limit: a look-up of a name can hang where no timeout reaches.
    workers = [threading.Thread(target=work, daemon=True) for _ in range(min(AT_ONCE, len(wanted)))]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(max(0, asker.until - time.monotonic()))
    return {one: told.get(one, NO_ANSWER) for one in wanted}
