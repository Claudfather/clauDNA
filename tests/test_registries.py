"""How the public registries are asked, and what of their answers counts: `scripts/registries.py`.

A stand-in on this computer plays every registry, behind the proxy variable and with a certificate of its own. So the
way out is the real one, and each address that is asked for is seen here.
"""

from __future__ import annotations

import gzip
import json
import shutil
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import registries  # noqa: E402

OUTSIDE = "elsewhere.example"
NAMED = [*registries.HOSTS.values(), OUTSIDE]
CERTIFICATE = """[req]
distinguished_name = who
x509_extensions = more
prompt = no
[who]
CN = stand-in
[more]
basicConstraints = critical,CA:TRUE
keyUsage = critical,digitalSignature,keyCertSign
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid
subjectAltName = """


class _StandIn(BaseHTTPRequestHandler):
    def do_CONNECT(self):  # noqa: N802
        self.server.connects.append(self.path)
        self.send_response(200)
        self.end_headers()
        self.host = self.path.split(":")[0]
        try:
            self.connection = self.server.tls.wrap_socket(self.connection, server_side=True)
        except OSError:
            return
        self.rfile, self.wfile = self.connection.makefile("rb"), self.connection.makefile("wb", 0)
        self.handle_one_request()
        self.close_connection = True

    def do_GET(self):  # noqa: N802
        address = self.host + self.path
        self.server.seen.append((address, dict(self.headers)))
        status, headers, body = self.server.answers.get(address, (404, {}, b"not found"))
        if callable(body):
            return body(self)
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Registry:
    """The stand-in: `says` sets an answer, `asked` is what was asked for."""

    def __init__(self, server, certificate: Path):
        self.server, self.env = server, {"SSL_CERT_FILE": str(certificate)}
        self.env["HTTPS_PROXY"] = f"http://127.0.0.1:{server.server_address[1]}"

    def says(self, address: str, body: object, status: int = 200, **headers: str) -> None:
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
        self.server.answers[address] = (status, headers, body.encode() if isinstance(body, str) else body)

    @property
    def asked(self) -> list[str]:
        return sorted(address for address, _ in self.server.seen)

    def npm(self, name: str, *versions: str, marked: tuple[str, ...] = (), latest: str | None = None) -> None:
        rows = {one: {"deprecated": "moved, run this"} if one in marked else {} for one in versions}
        tags = {"latest": latest or versions[-1]}
        self.says(f"registry.npmjs.org/{name.replace('/', '%2F')}", {"versions": rows, "dist-tags": tags})

    def pypi(self, name: str, *versions: str, withdrawn: tuple[str, ...] = (), status: str = "active") -> None:
        files = [{"filename": f"{name.replace('-', '_')}-{one}.tar.gz", "yanked": one in withdrawn} for one in versions]
        files += [dict(row, filename=row["filename"][:-7] + "-py3-none-any.whl") for row in files]
        answer = {"versions": list(versions), "files": files, "project-status": {"status": status}}
        self.says(f"pypi.org/simple/{name}/", answer)

    def crate(self, where: str, *versions: str, withdrawn: tuple[str, ...] = ()) -> None:
        rows = [json.dumps({"vers": one, "yanked": one in withdrawn}) for one in versions]
        self.says(f"index.crates.io/{where}", "\n".join(rows) + "\n")

    def go(self, where: str, *versions: str) -> None:
        self.says(f"proxy.golang.org/{where}/@v/list", "".join(f"{one}\n" for one in versions))

    def ends(self, product: str, **lines: str | bool | None) -> None:
        """Each release line with the day it ended, True where no day is known, False while it goes on."""
        rows = [
            {"name": name, "isEol": on if on is None else bool(on), "eolFrom": on if isinstance(on, str) else None}
            for name, on in lines.items()
        ]
        self.says(f"endoflife.date/api/v1/products/{product}", {"result": {"name": product, "releases": rows}})


@pytest.fixture(scope="session")
def certificate(tmp_path_factory) -> Path:
    openssl = shutil.which("openssl") or pytest.skip("needs openssl for the stand-in's certificate")
    folder = tmp_path_factory.mktemp("certificate")
    (folder / "form").write_text(CERTIFICATE + ",".join(f"DNS:{host}" for host in NAMED) + "\n")
    command = [openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-config", "form"]
    subprocess.run([*command, "-keyout", "key", "-out", "both"], cwd=folder, capture_output=True, check=True)
    return folder / "both"


@pytest.fixture
def registry(certificate):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StandIn)
    server.daemon_threads = True
    server.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.tls.load_cert_chain(certificate, certificate.with_name("key"))
    server.answers, server.seen, server.connects = {}, [], []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield Registry(server, certificate)
    server.shutdown()
    server.server_close()


@pytest.fixture
def ask(registry, monkeypatch, tmp_path):
    """Asks one registry about one package, as the script does."""
    for name, value in {**registry.env, "HOME": str(tmp_path), "NO_PROXY": "", "no_proxy": ""}.items():
        monkeypatch.setenv(name, value)
    for name in ("https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)

    def one(where: str, name: str, hosts: tuple[str, ...] = tuple(registries.HOSTS.values())) -> object:
        return registries.ask([(where, name)], hosts)[where, name]

    return one


def test_npm_says_its_versions_and_which_are_marked(registry, ask):
    registry.npm("@shop/ui", "1.0.0", "1.1.0", "2.0.0", "not a version", marked=("1.0.0",), latest="1.1.0")
    told = ask("npm", "@shop/ui")
    assert told == {"versions": ["1.0.0", "1.1.0", "2.0.0"], "marked": {"1.0.0": "deprecated"}, "newest": "1.1.0"}
    assert registry.asked == ["registry.npmjs.org/@shop%2Fui"]


def test_an_empty_mark_of_npm_is_none(registry, ask):
    rows = {"1.0.0": {"deprecated": ""}, "1.1.0": {"deprecated": False}}
    registry.says("registry.npmjs.org/ms", {"versions": rows, "dist-tags": {"latest": "a/../b"}})
    assert ask("npm", "ms") == {"versions": ["1.0.0", "1.1.0"], "marked": {}, "newest": None}


def test_pypi_says_what_is_withdrawn_and_how_the_project_stands(registry, ask):
    registry.pypi("typing-extensions", "4.0", "4.1.0", "4.2.0", withdrawn=("4.1.0",), status="archived")
    told = ask("pypi", "typing-extensions")
    assert told["versions"] == ["4.0", "4.1.0", "4.2.0"]
    assert (told["marked"], told["project"]) == ({"4.1.0": "withdrawn"}, "archived")


def test_a_version_of_pypi_counts_as_withdrawn_only_with_all_its_files(registry, ask):
    files = [{"filename": "ms-1.0.tar.gz", "yanked": "a text"}, {"filename": "ms-1.0-py3-none-any.whl", "yanked": False}]
    files += [{"filename": "ms-1.1.0.zip", "yanked": "a text"}]
    registry.says("pypi.org/simple/ms/", {"versions": ["1.0", "1.1"], "files": files})
    told = ask("pypi", "ms")
    assert (told["marked"], told["project"]) == ({"1.1": "withdrawn"}, None)


@pytest.mark.parametrize(
    "name, where",
    [("a", "1/a"), ("ab", "2/ab"), ("abc", "3/a/abc"), ("serde", "se/rd/serde"), ("Inflector", "in/fl/inflector")],
)
def test_crates_io_is_asked_at_the_crates_place(registry, ask, name, where):
    registry.crate(where, "1.0.0", "1.1.0", withdrawn=("1.0.0",))
    assert ask("crates.io", name) == {"versions": ["1.0.0", "1.1.0"], "marked": {"1.0.0": "withdrawn"}}


@pytest.mark.parametrize(
    "module, where, later",
    [
        ("github.com/Shop/API", "github.com/!shop/!a!p!i", ["github.com/!shop/!a!p!i/v2", "github.com/!shop/!a!p!i/v3"]),
        ("example.com/pay/v2", "example.com/pay/v2", ["example.com/pay/v3"]),
        ("gopkg.in/yaml.v2", "gopkg.in/yaml.v2", ["gopkg.in/yaml.v3"]),
    ],
)
def test_go_is_asked_for_the_later_first_numbers_too(registry, ask, module, where, later):
    registry.go(where, "v2.0.1" if "v2" in where else "v1.0.0")
    for path in later:
        registry.go(path, f"v{path[-1]}.0.0")
    versions = ask("go", module)["versions"]
    assert versions == ["v2.0.1" if "v2" in where else "v1.0.0", *(f"v{path[-1]}.0.0" for path in later)]
    assert len(registry.asked) == len(later) + 2  # the module, each later one, and the first that isn't there


def test_go_goes_on_after_the_first_numbers_that_share_the_path(registry, ask):
    registry.go("example.com/old", "v1.0.0", "v3.0.0+incompatible")
    registry.go("example.com/old/v4", "v4.0.0")
    assert ask("go", "example.com/old")["versions"] == ["v1.0.0", "v3.0.0+incompatible", "v4.0.0"]


def test_the_end_of_a_release_line(registry, ask):
    registry.ends("django", **{"5.2": False, "4.2": "2026-04-07", "1.0": True, "0.9": None})
    rows = ask("end", "django")["lines"]
    assert rows == [
        {"name": "5.2", "ended": False, "on": None},
        {"name": "4.2", "ended": True, "on": "2026-04-07"},
        {"name": "1.0", "ended": True, "on": None},
        {"name": "0.9", "ended": None, "on": None},
    ]


def test_a_day_or_a_name_out_of_form_is_dropped(registry, ask):
    registry.ends("django", **{"4.2": "soon, see here", "run this": True})
    assert ask("end", "django")["lines"] == [{"name": "4.2", "ended": True, "on": None}]


def test_no_login_goes_out_and_the_client_says_nothing_of_the_person(registry, ask, tmp_path):
    (tmp_path / ".npmrc").write_text("//registry.npmjs.org/:_authToken=made-up\nregistry=https://elsewhere.example/\n")
    (tmp_path / ".netrc").write_text("machine registry.npmjs.org login shop password made-up\n")
    (tmp_path / ".netrc").chmod(0o600)
    registry.npm("ms", "1.0.0")
    ask("npm", "ms")
    [(address, headers)] = registry.server.seen
    assert address == "registry.npmjs.org/ms"
    assert headers["User-Agent"] == "package-check"
    assert set(headers) == {"Host", "User-Agent", "Accept", "Accept-Encoding", "Connection"}


@pytest.mark.parametrize(
    "target",
    [
        f"https://{OUTSIDE}/ms",
        "http://registry.npmjs.org/ms2",
        "https://registry.npmjs.org:8443/ms2",
        "https://shop@registry.npmjs.org/ms2",
        "https://pypi.org/ms2",
    ],
)
def test_it_follows_to_no_other_address(registry, ask, target):
    registry.says("registry.npmjs.org/ms", b"", 302, Location=target)
    assert ask("npm", "ms", ("registry.npmjs.org",)) == "sent the question on to another address"
    assert registry.server.connects == ["registry.npmjs.org:443"]


def test_it_follows_within_the_hosts_that_were_allowed(registry, ask):
    registry.says("pypi.org/simple/ms/", b"", 301, Location="/simple/ms2/")
    registry.pypi("ms2", "1.0")
    assert ask("pypi", "ms")["versions"] == ["1.0"]


def test_a_host_that_was_not_allowed_is_not_asked(registry, ask):
    registry.npm("ms", "1.0.0")
    assert ask("npm", "ms", ("pypi.org",)) == "wasn't asked"
    assert registry.server.connects == []


def test_a_packed_answer_is_read(registry, ask):
    body = gzip.compress(json.dumps({"versions": {"1.0.0": {}}}).encode())
    registry.says("registry.npmjs.org/ms", body, **{"Content-Encoding": "gzip"})
    assert ask("npm", "ms")["versions"] == ["1.0.0"]


@pytest.mark.parametrize("packed", [True, False])
def test_an_answer_over_the_limit_is_dropped(registry, ask, monkeypatch, packed):
    monkeypatch.setattr(registries, "LARGEST", 10_000)
    body = json.dumps({"versions": {"1.0.0": {}}, "x": "x" * 20_000}).encode()
    headers = {"Content-Encoding": "gzip"} if packed else {}
    registry.says("registry.npmjs.org/ms", gzip.compress(body) if packed else body, **headers)
    assert ask("npm", "ms") == "gave an answer that is too large"


@pytest.mark.parametrize("body", [b"<html>", b"[1]", b'{"versions": 3}', b'{"versions": {"1.0.0": 3}}', b"\xff\xfe"])
def test_an_answer_that_cannot_be_read(registry, ask, body):
    registry.says("registry.npmjs.org/ms", body)
    assert ask("npm", "ms") == "gave an answer that can't be read"


LONG_NAMES = """
import json, registries

class One:
    def get(self, *_):
        row = {"filename": "shop-1" + ".0" * 200_000 + "x.tar.gz", "yanked": True}
        return json.dumps({"versions": ["1.0", "1.0.0-" + "a" * 40 + "--b"], "files": [row]})

print(registries.pypi(One(), "shop"))
"""


def test_a_long_version_name_is_out_of_form():
    """In a process of its own, with a limit on its time."""
    command = [sys.executable, "-B", "-c", LONG_NAMES]
    done = subprocess.run(command, cwd=Path(registries.__file__).parent, capture_output=True, text=True, timeout=20)
    assert done.stdout == "{'versions': ['1.0'], 'marked': {}, 'project': None}\n", done.stderr


def _says(*parts: bytes):
    def answer(handler) -> None:
        for part in parts:
            handler.wfile.write(part)

    return answer


OK = b"HTTP/1.1 200 OK\r\n"
BROKEN = {
    "before its length": _says(OK, b"Content-Length: 90\r\n\r\n", b"v1.0.0\nv1.1.0\n"),
    "between two parts": _says(OK, b"Transfer-Encoding: chunked\r\n\r\n", b"7\r\nv1.0.0\n\r\n"),
    "inside a part": _says(OK, b"Transfer-Encoding: chunked\r\n\r\n", b"40\r\nv1.0.0\n"),
    "while packed": _says(OK, b"Content-Encoding: gzip\r\n\r\n", gzip.compress(b"v1.0.0\n" * 9)[:-9]),
    "before it begins": _says(),
    "without being HTTP": _says(b"v1.0.0\n"),
}


@pytest.mark.parametrize("answer", BROKEN.values(), ids=BROKEN)
def test_an_answer_that_breaks_off(registry, ask, answer):
    """It counts as none, and what is asked after it is still asked."""
    wanted = [("go", f"example.com/part-{n}") for n in range(registries.AT_ONCE)]
    for _, module in wanted:
        registry.server.answers[f"proxy.golang.org/{module}/@v/list"] = (200, {}, answer)
    registry.npm("ms", "1.0.0")
    told = registries.ask([*wanted, ("npm", "ms")], tuple(registries.HOSTS.values()))
    assert [told[one] for one in wanted] == ["gave no answer"] * len(wanted)
    assert told["npm", "ms"]["versions"] == ["1.0.0"]


@pytest.mark.parametrize("status, why", [(404, "has no such package"), (410, "has no such package"), (403, "gave no answer")])
def test_a_package_that_the_registry_does_not_give(registry, ask, status, why):
    registry.says("registry.npmjs.org/ms", b"{}", status)
    assert ask("npm", "ms") == why


def test_without_a_network_it_says_so(registry, ask, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    assert ask("npm", "ms") == "gave no answer"


def test_a_certificate_that_is_not_accepted_is_named(registry, ask, monkeypatch, tmp_path):
    (tmp_path / "none").write_text("")
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("SSL_CERT_DIR", str(tmp_path / "no-folder"))
    assert ask("npm", "ms") == "has a certificate that this Python doesn't accept"


def _silent(handler) -> None:
    time.sleep(3)


def _drips(handler) -> None:
    handler.send_response(200)
    handler.end_headers()
    for _ in range(40):
        try:
            handler.wfile.write(b" ")
        except OSError:
            return
        time.sleep(0.1)


@pytest.mark.parametrize("slow, limit", [(_silent, "SILENT"), (_drips, "CALL"), (_silent, "WHOLE"), (_drips, "WHOLE")])
def test_every_limit_on_time_ends_the_wait(registry, ask, monkeypatch, slow, limit):
    monkeypatch.setattr(registries, limit, 0.5)
    registry.server.answers["registry.npmjs.org/ms"] = (200, {}, slow)
    began = time.monotonic()
    assert ask("npm", "ms") == "gave no answer"
    assert time.monotonic() - began < 2


def test_a_host_that_gives_no_answer_is_not_asked_for_everything(registry, ask):
    wanted = [("npm", f"package-{n}") for n in range(60)]
    for _, name in wanted:
        registry.says(f"registry.npmjs.org/{name}", b"", 503)
    told = registries.ask(wanted, ("registry.npmjs.org",))
    assert set(told.values()) == {"gave no answer"} and len(told) == 60
    assert len(registry.asked) < 20


def test_one_that_fails_among_others_stops_nothing(registry, ask):
    wanted = [("npm", f"package-{n}") for n in range(30)]
    for n, (_, name) in enumerate(wanted):
        registry.says(f"registry.npmjs.org/{name}", {"versions": {"1.0.0": {}}}, 503 if n % 4 == 3 else 200)
    told = registries.ask(wanted, ("registry.npmjs.org",))
    assert sum(isinstance(one, dict) for one in told.values()) == 23
