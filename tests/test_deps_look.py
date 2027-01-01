"""What of a project's packages is old and what of that matters: the `look` of `scripts/deps.py`."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys

import pytest
from test_deps import SCRIPT, _lock, _npm, _project, _read
from test_first_map import _env, _write
from test_registries import certificate, registry  # noqa: F401  fixtures

NPM, PYPI, END = "registry.npmjs.org", "pypi.org", "endoflife.date"
ALL = f"{NPM},{PYPI},index.crates.io,proxy.golang.org,{END}"


def _run(tmp_path, repo, registry, *args, code=0):  # noqa: F811
    command = [sys.executable, "-B", str(SCRIPT), *args]
    done = subprocess.run(command, cwd=repo, env=_env(tmp_path) | registry.env, capture_output=True, text=True)
    assert done.returncode == code, done.stdout + done.stderr
    return json.loads(done.stdout) if not code else {"error": done.stderr}


def _look(tmp_path, repo, registry, *args, ask=ALL):  # noqa: F811
    return _run(tmp_path, repo, registry, "look", "--ask", ask, *args)


def _yes(tmp_path, repo, registry, private=None, code=0):  # noqa: F811
    """The look after a yes, by the command that `read` gives. With `private`, after an answer in numbers."""
    commands = _read(tmp_path, repo)["commands"]
    command = commands["with_unknown" if private is None else "with_private"]
    command = command if private is None else command.replace("NUMBERS", shlex.quote(private))
    return _run(tmp_path, repo, registry, *shlex.split(command)[3:], code=code)


def _node(tmp_path, dev=(), **versions):
    """A Node project that names these packages, one on each line of its `package.json` from line 3 on."""
    names = {name: version for name, version in versions.items()}
    run = {name: one for name, one in names.items() if name not in dev}
    kinds = {"dependencies": run, "devDependencies": {name: names[name] for name in dev}}
    installed = {f"node_modules/{name}": _npm(name, one) for name, one in names.items()}
    files = {"package.json": json.dumps(kinds, indent=2), "package-lock.json": _lock(root=kinds, **installed)}
    return _project(tmp_path, **files)


TRUST = "Such a tool can run the project's own files: use it only in a project you trust."
KNOWN_FAULTS = "Known faults aren't part of this look: `/claudna:audit security` looks for them."


def _numbered(answer):
    return [line for line in answer["show"] if line[:1].isdigit() and ". " in line[:4]]


def test_the_whole_list(tmp_path, registry):  # noqa: F811
    versions = {"jest": "29.7.0", "ms": "2.0.0", "react": "17.0.2", "request": "2.88.2", "semver": "7.5.0"}
    repo = _node(tmp_path, dev=("jest",), **versions, zod="3.0.0")
    (repo / "requirements.txt").write_text("Django==3.2.25\n")
    (repo / "yarn.lock").write_text("x\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, env=_env(tmp_path), check=True)
    registry.npm("jest", "29.7.0", "30.5.2")
    registry.npm("ms", "2.0.0", "2.1.3")
    registry.npm("react", "17.0.2", "18.3.1", "19.3.1")
    registry.npm("request", "2.88.2", marked=("2.88.2",))
    registry.npm("semver", "7.5.0", "7.7.1")
    registry.npm("zod", "3.0.0")
    registry.pypi("django", "3.2.25", "6.1")
    registry.ends("django", **{"6.1": False, "5.2": False, "3.2": "2024-04-01"})
    registry.ends("react", **{"19": False, "17": False})
    answer = _yes(tmp_path, repo, registry)
    assert answer["show"] == [
        "7 packages named by this project, 1 of them current.",
        "",
        "Without support",
        "1. django 3.2.25, requirements.txt:1 — its line ended on 2024-04-01 (endoflife.date). "
        "Lines with support: 6.1, 5.2.",
        "2. request 2.88.2, package.json:5 — the registry marks it as deprecated.",
        "",
        "Jumps that can break something",
        "3. react 17.0.2 to 19.3.1, package.json:4 — 2 major versions.",
        "4. jest 29.7.0 to 30.5.2, package.json:10, only for development — 1 major version.",
        "",
        "Small raises, together (the first number stays, which is no promise)",
        "5. ms, semver",
        "   Not run: npm install -- 'ms@2.1.3' 'semver@7.7.1'",
        "",
        "Not looked at",
        "- yarn.lock: this look doesn't read such a file. `yarn outdated` answers for it.",
        TRUST,
        "",
        "For 4 packages nobody names an end of support.",
        KNOWN_FAULTS,
    ]
    assert answer["one_line"] == (
        "2 without support (django, request), 2 jumps, 2 small raises: `/claudna:audit deps` lists them. "
        "Not everything was looked at."
    )
    assert answer["findings"][:3] == [
        {
            "file": "requirements.txt",
            "lines": "1",
            "name": "django",
            "kind": "without support",
            "finding": "django 3.2.25: its line ended on 2024-04-01 (endoflife.date). Lines with support: 6.1, 5.2.",
            "security": False,
        },
        {
            "file": "package.json",
            "lines": "5",
            "name": "request",
            "kind": "without support",
            "finding": "request 2.88.2: the registry marks it as deprecated.",
            "security": False,
        },
        {
            "file": "package.json",
            "lines": "4",
            "name": "react",
            "kind": "jump",
            "finding": "react 17.0.2 to 19.3.1: 2 major versions.",
            "security": False,
        },
    ]
    assert answer["findings"][4] == {
        "file": "package.json",
        "name": "package.json",
        "kind": "small raises",
        "finding": "Small raises: ms, semver",
        "security": False,
    }


def test_at_most_ten_lines_and_the_rest_counted(tmp_path, registry):  # noqa: F811
    versions = {f"old-{n:02}": "1.0.0" for n in range(4)} | {f"jump-{n:02}": "1.0.0" for n in range(12)}
    repo = _node(tmp_path, **versions, small="1.0.0")
    for name in versions:
        later = () if name.startswith("old") else ("2.0.0",)
        registry.npm(name, "1.0.0", *later, marked=("1.0.0",) if name.startswith("old") else ())
    registry.npm("small", "1.0.0", "1.1.0")
    answer = _look(tmp_path, repo, registry)
    assert [line.split(".")[0] for line in _numbered(answer)] == [str(n) for n in range(1, 11)]
    assert "and 7 more jumps" in answer["show"] and _numbered(answer)[-1] == "10. small"
    assert len(answer["findings"]) == 10 and len(answer["more"]) == 7
    assert answer["more"][0] == "jump-05 1.0.0 to 2.0.0, package.json:12 — 1 major version."


def test_read_gives_the_command_with_only_the_hosts_it_needs(tmp_path, registry):  # noqa: F811
    repo = _node(tmp_path, ms="1.0.0")
    answer = _read(tmp_path, repo)
    assert answer["commands"] == {"look": f"python3 -B {shlex.quote(str(SCRIPT))} look --ask {NPM}"}
    assert "question" not in answer and "`look`" in answer["next"]
    registry.npm("ms", "1.0.0")
    _run(tmp_path, repo, registry, *shlex.split(answer["commands"]["look"])[3:])
    assert registry.asked == [f"{NPM}/ms"]


def test_names_from_an_unknown_source_are_asked_about_only_after_a_yes(tmp_path, registry):  # noqa: F811
    text = "module x.example/y\n\nrequire (\n\tx.example/pay v1.0.0\n\tx.example/Mail v1.2.0\n)\n"
    repo = _project(tmp_path, **{"go.mod": text, "requirements.txt": "django==5.2\n"})
    answer = _read(tmp_path, repo)
    assert answer["question"] == (
        "No file says where these 3 packages come from: 1 x.example/Mail, 2 x.example/pay, 3 django. May I ask "
        "proxy.golang.org about 1 and 2, pypi.org about 3, and endoflife.date about django? Only the names are sent. "
        "Say yes, no, or the numbers that should stay private."
    )
    assert answer["next"] == (
        "Ask the person `question` as it stands, once. After a clear yes run `with_unknown`, after a clear no "
        "`with_none`. After clear numbers of what stays private run `with_private`, with them in place of NUMBERS, "
        "such as 2,5 or 4-9. After any other answer, with `--auto`, or where nobody can answer, run `look`."
    )
    commands = answer["commands"]
    assert commands["look"].endswith(" look")
    asks = rf" look --ask {PYPI},proxy.golang.org,{END} --with-unknown [0-9a-f]{{8}}"
    assert re.search(asks + "$", commands["with_unknown"])
    assert commands["with_private"] == commands["with_unknown"] + " --private NUMBERS"
    assert re.search(" look --with-unknown [0-9a-f]{8} --private 1-3$", commands["with_none"])
    without = _run(tmp_path, repo, registry, "look")
    assert registry.server.connects == []
    assert without["show"][0] == "3 packages named by this project, none of them looked at."
    assert without["show"][2:] == [
        "Not looked at",
        "- django, x.example/Mail, x.example/pay: no file names a source. `/claudna:audit deps` asks you about them "
        "first.",
        "",
        KNOWN_FAULTS,
    ]
    registry.go("x.example/pay", "v1.0.0")
    registry.go("x.example/!mail", "v1.2.0", "v1.3.0")
    registry.pypi("django", "5.2")
    registry.ends("django", **{"5.2": False})
    answer = _yes(tmp_path, repo, registry)
    assert _numbered(answer) == ["1. x.example/Mail"]
    assert "   Not run: go get -- 'x.example/Mail@v1.3.0'" in answer["show"]


def test_the_question_names_a_package_once(tmp_path):
    repo = _project(tmp_path, **{"requirements.txt": "flask==3.0.0\n", "tools/requirements.txt": "flask==2.3.0\n"})
    answer = _read(tmp_path, repo)
    assert len(answer["source_unknown"]) == 2
    assert answer["question"] == (
        "No file says where this package comes from: flask. May I ask pypi.org about it? Only the name is sent. If it "
        "should stay private, say no: then it isn't looked at."
    )
    assert "with_private" not in answer["commands"] and "NUMBERS" not in answer["next"]
    assert answer["commands"]["with_none"].endswith(" --private 1")


def test_a_package_that_both_sites_know(tmp_path):
    answer = _read(tmp_path, _project(tmp_path, **{"requirements.txt": "django==5.2\n"}))
    assert ": django. May I ask pypi.org and endoflife.date about it? " in answer["question"]


SHOP = "acme-mailer==1.4.0\ndjango==5.2\nflask==3.0.0\n"


def test_an_answer_in_numbers_keeps_those_names_here(tmp_path, registry):  # noqa: F811
    repo = _project(tmp_path, **{"requirements.txt": SHOP})
    assert _read(tmp_path, repo)["question"] == (
        "No file says where these 3 packages come from: 1 acme-mailer, 2 django, 3 flask. May I ask pypi.org about "
        "them, and endoflife.date about django? Only the names are sent. Say yes, no, or the numbers that should stay "
        "private."
    )
    registry.pypi("django", "5.2")
    registry.pypi("flask", "3.0.0", "3.1.2")
    registry.ends("django", **{"5.2": False})
    answer = _yes(tmp_path, repo, registry, private="1")
    assert len(registry.asked) == 3 and "acme" not in " ".join(registry.asked)
    assert _numbered(answer) == ["1. flask"]
    assert answer["show"][0] == "3 packages named by this project, 1 of them current, 1 not looked at."
    assert "- acme-mailer: kept private, as you asked." in answer["show"]


def test_what_stays_private_is_sent_from_no_other_file(tmp_path, registry):  # noqa: F811
    def lock(**rows):
        installed = {f"node_modules/{name}": row for name, row in rows.items()}
        return _lock(root={"dependencies": dict.fromkeys(rows, "1")}, **installed)

    files = {
        "a/package-lock.json": lock(ms={"version": "1.0.0"}, zod={"version": "1.0.0"}),
        "b/package-lock.json": lock(ms={"version": "1.1.0"}),
        "c/package-lock.json": lock(ms=_npm("ms", "1.2.0")),
    }
    repo = _project(tmp_path, **files)
    answer = _read(tmp_path, repo)
    assert [(row["n"], row["name"], row["version"]) for row in answer["source_unknown"] + answer["packages"]] == [
        (1, "ms", "1.0.0"),
        (2, "zod", "1.0.0"),
        (3, "ms", "1.1.0"),
        (4, "ms", "1.2.0"),
    ]
    registry.npm("zod", "1.0.0")
    answer = _yes(tmp_path, repo, registry, private="1")
    assert registry.asked == [f"{NPM}/zod"]
    assert "- ms: kept private, as you asked." in answer["show"]


TOOLS = "npm |pnpm |yarn |bun |pip |uv |poetry |pdm |pipenv |cargo |go "


@pytest.mark.parametrize("answered", ["with_unknown", "with_private", "with_none", "look"])
def test_no_tool_that_would_send_a_kept_name_is_named(tmp_path, registry, answered):  # noqa: F811
    lock = _lock(root={"dependencies": {"acme-ui": "1", "ms": "1"}}, **{
        "node_modules/acme-ui": {"version": "1.0.0"},
        "node_modules/ms": _npm("ms", "1.0.0"),
    })
    repo = _project(tmp_path, **{"package-lock.json": lock, "yarn.lock": "x\n", "Gemfile.lock": "x\n"})
    registry.npm("ms", "1.0.0", "1.1.0")
    registry.npm("acme-ui", "1.0.0")
    answer = _read(tmp_path, repo)
    assert "npm outdated" not in json.dumps(answer) and "yarn outdated" not in json.dumps(answer)
    command = answer["commands"].get(answered, answer["commands"]["with_none"])
    answer = _run(tmp_path, repo, registry, *shlex.split(command)[3:])
    small = {"with_unknown": "   Not run: npm install -- 'ms@1.1.0'"}.get(answered, "   New versions: ms 1.1.0")
    rows = {
        "with_unknown": [
            "- Gemfile.lock: this look doesn't read such a file. `bundle outdated` answers for it.",
            "- yarn.lock: this look doesn't read such a file. `yarn outdated` answers for it.",
        ],
        "look": [
            "- acme-ui: no file names a source. `/claudna:audit deps` asks you about it first.",
            "- yarn.lock: this look doesn't read such a file.",
            "- Gemfile.lock: this look doesn't read such a file. `bundle outdated` answers for it.",
        ],
    }
    kept = ["- acme-ui: kept private, as you asked.", *rows["look"][1:]]
    assert answer["show"][2:-3] == [
        "Small raises, together (the first number stays, which is no promise)",
        "1. ms",
        small,
        "",
        "Not looked at",
        *rows.get(answered, kept),
        TRUST,
    ]
    assert answered == "with_unknown" or not re.search(f"[`:] ?({TOOLS})|\"({TOOLS})", json.dumps(answer))


def test_another_registrys_tool_is_still_named(tmp_path, registry):  # noqa: F811
    repo = _node(tmp_path, ms="1.0.0")
    (repo / "requirements.txt").write_text("acme-mailer==1.4.0\nidna==3.0\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, env=_env(tmp_path), check=True)
    registry.npm("ms", "1.0.0", "1.1.0")
    registry.pypi("idna", "3.0", "3.7")
    assert _yes(tmp_path, repo, registry, private="1")["show"][2:] == [
        "Small raises, together (the first number stays, which is no promise)",
        "1. idna, ms",
        "   Not run: npm install -- 'ms@1.1.0'",
        "   To change in requirements.txt: 'idna==3.7'",
        TRUST,
        "",
        "Not looked at",
        "- acme-mailer: kept private, as you asked.",
        "",
        "For 2 packages nobody names an end of support.",
        KNOWN_FAULTS,
    ]


def test_names_that_nobody_was_asked_about_are_sent_by_no_tool(tmp_path, registry):  # noqa: F811
    idna = '[[package]]\nname = "idna"\nversion = "3.0"\nsource = { registry = "https://pypi.org/simple" }\n'
    shop = '[[package]]\nname = "shop"\nsource = { virtual = "." }\ndependencies = [\n    { name = "idna" },\n]\n'
    files = {"api/requirements.txt": "# the shop's own\nacme-mailer>=1.4\ndjango\n", "uv.lock": idna + shop}
    repo = _project(tmp_path, **files, **{"yarn.lock": "x\n"})
    registry.pypi("idna", "3.0", "3.7")
    answer = _read(tmp_path, repo)
    assert "question" not in answer and list(answer["commands"]) == ["look"]
    rows = [(row["what"], row["command"]) for row in answer["not_looked_at"]]
    assert rows == [("acme-mailer", ""), ("django", ""), ("yarn.lock", "yarn outdated")]
    answer = _run(tmp_path, repo, registry, *shlex.split(answer["commands"]["look"])[3:])
    assert answer["show"][2:] == [
        "Small raises, together (the first number stays, which is no promise)",
        "1. idna",
        "   New versions: idna 3.7",
        "",
        "Not looked at",
        "- acme-mailer, django: no file says which version is in use.",
        "- yarn.lock: this look doesn't read such a file. `yarn outdated` answers for it.",
        TRUST,
        "",
        "For 1 package nobody names an end of support.",
        KNOWN_FAULTS,
    ]


def test_after_a_yes_a_name_that_stood_in_no_question_gets_its_reason_alone(tmp_path, registry):  # noqa: F811
    text = "idna==3.0\nacme-mailer>=1.4\nflask==3.1.2\n"
    repo = _project(tmp_path, **{"requirements.txt": text, "docs/poetry.lock": "x\n", "yarn.lock": "x\n"})
    registry.pypi("idna", "3.0", "3.7")
    assert "acme-mailer" not in _read(tmp_path, repo)["question"]
    assert _yes(tmp_path, repo, registry)["show"][2:-3] == [
        "Small raises, together (the first number stays, which is no promise)",
        "1. idna",
        "   To change in requirements.txt: 'idna==3.7'",
        "",
        "Not looked at",
        "- docs/poetry.lock: this look doesn't read such a file.",
        "- acme-mailer: no file says which version is in use.",
        "- flask: pypi.org has no such package.",
        "- yarn.lock: this look doesn't read such a file. `yarn outdated` answers for it.",
        TRUST,
    ]


def test_a_package_with_a_source_of_its_own_gets_its_reason_alone(tmp_path, registry):  # noqa: F811
    uv = '[[package]]\nname = "shop"\nsource = { virtual = "." }\n'
    uv += 'dependencies = [\n    { name = "acme-mailer" },\n    { name = "idna" },\n]\n'
    uv += '\n[[package]]\nname = "acme-mailer"\nversion = "1.0.0"\n'
    uv += 'source = { registry = "https://pkgs.shop.example/simple" }\n'
    uv += '\n[[package]]\nname = "idna"\nversion = "1.0.0"\nsource = { registry = "https://pypi.org/simple" }\n'
    index = "registry+https://github.com/rust-lang/crates.io-index"
    cargo = '[[package]]\nname = "shop"\nversion = "0.1.0"\ndependencies = [\n "acme-pay",\n "serde",\n]\n'
    cargo += '\n[[package]]\nname = "acme-pay"\nversion = "1.0.0"\n'
    cargo += 'source = "registry+https://pkgs.shop.example/index"\n'
    cargo += f'\n[[package]]\nname = "serde"\nversion = "1.0.0"\nsource = "{index}"\n'
    lock = _lock(root={"dependencies": {"acme-ui": "1", "ms": "1"}}, **{
        "node_modules/acme-ui": {"version": "1.0.0", "resolved": "https://npm.shop.example/acme-ui-1.0.0.tgz"},
        "node_modules/ms": _npm("ms", "1.0.0"),
    })
    files = {"package-lock.json": lock, "web/yarn.lock": "x\n", "uv.lock": uv, "Cargo.lock": cargo}
    files["Cargo.toml"] = '[dependencies]\nacme-pay = "1"\nserde = "1"\n'
    registry.npm("ms", "1.0.0", "1.1.0")
    registry.pypi("idna", "1.0.0", "1.1.0")
    registry.crate("se/rd/serde", "1.0.0", "1.1.0")
    repo = _project(tmp_path, **files)
    assert _look(tmp_path, repo, registry)["show"][2:-3] == [
        "Small raises, together (the first number stays, which is no promise)",
        "1. idna, ms, serde",
        "   Not run: cargo update -- 'serde@1.0.0'",
        "   Not run: npm install -- 'ms@1.1.0'",
        "   Not run: uv lock --upgrade-package 'idna==1.1.0'",
        TRUST,
        "",
        "Not looked at",
        "- acme-mailer, acme-pay, acme-ui: from another address than the public registry.",
        "- web/yarn.lock: this look doesn't read such a file.",
    ]
    assert not any("acme" in path for path in registry.asked)


def test_without_a_command_nothing_is_said_about_tools(tmp_path, registry):  # noqa: F811
    repo = _project(tmp_path, **{"requirements.txt": "flask==3.0.0\n"})
    registry.pypi("flask", "3.0.0", "3.1.2")
    assert TRUST not in _yes(tmp_path, repo, registry)["show"]


@pytest.mark.parametrize("private", ["0", "4", "1,4", "2-4", "3-2", "1,,2", "", "NUMBERS", "flask", "-1"])
def test_only_numbers_of_the_question_are_taken_and_else_nothing_is_sent(tmp_path, registry, private):  # noqa: F811
    repo = _project(tmp_path, **{"requirements.txt": SHOP})
    error = _yes(tmp_path, repo, registry, private=private, code=2)["error"]
    assert registry.server.connects == []
    assert "nothing was sent: the numbers in the question go from 1 to 3, and " in error
    assert "Tell the person, and run `look`" in error


def test_numbers_without_the_yes_they_belong_to_send_nothing(tmp_path, registry):  # noqa: F811
    repo = _project(tmp_path, **{"requirements.txt": SHOP})
    error = _run(tmp_path, repo, registry, "look", "--ask", ALL, "--private", "1", code=2)["error"]
    assert registry.server.connects == [] and "nothing was sent: --private goes with --with-unknown" in error


def test_an_answer_counts_for_the_list_that_was_shown(tmp_path, registry):  # noqa: F811
    repo = _project(tmp_path, **{"requirements.txt": SHOP})
    commands = _read(tmp_path, repo)["commands"]
    (repo / "requirements.txt").write_text("acme-api==1.0\n" + SHOP)
    for command in (commands["with_unknown"], commands["with_private"].replace("NUMBERS", "1")):
        error = _run(tmp_path, repo, registry, *shlex.split(command)[3:], code=2)["error"]
        assert "nothing was sent: the packages aren't those of the question any more. Run `read` again" in error
    assert registry.server.connects == []


def test_many_names_stand_in_lines_with_their_numbers(tmp_path, registry):  # noqa: F811
    names = [f"acme-part-{n:02}" for n in range(1, 31)]
    repo = _project(tmp_path, **{"requirements.txt": "".join(f"{name}==1.0\n" for name in names)})
    first, *lines, last = _read(tmp_path, repo)["question"].split("\n")
    assert first == "No file says where these 30 packages come from:"
    assert " ".join(lines).split(", ") == [f"{n} {name}" for n, name in enumerate(names, 1)]
    assert len(lines) > 3 and all(line[0].isdigit() and len(line) <= 100 for line in lines)
    assert last == (
        "May I ask pypi.org about them? Only the names are sent. Say yes, no, or the numbers that should stay private."
    )
    answer = _yes(tmp_path, repo, registry, private="2-10,12-30")
    assert sorted(re.findall("acme-part-[0-9]+", " ".join(registry.asked))) == ["acme-part-01", "acme-part-11"]
    assert "- acme-part-02, acme-part-03, acme-part-04 and 25 more: kept private, as you asked. " in (
        " ".join(answer["show"])
    )


def test_what_was_left_stands_apart(tmp_path, registry):  # noqa: F811
    repo = _node(tmp_path, ms="1.0.0", react="17.0.2", vue="2.7.0")
    registry.npm("ms", "1.0.0", "1.1.0")
    registry.npm("react", "17.0.2", "18.0.0")
    registry.npm("vue", "2.7.0", "3.0.0")
    numbers = {row["name"]: row["n"] for row in _read(tmp_path, repo)["packages"]}
    answer = _look(tmp_path, repo, registry, "--left", f"{numbers['react']},small")
    assert _numbered(answer) == ["1. vue 2.7.0 to 3.0.0, package.json:5 — 1 major version."]
    assert answer["left"] == [
        {"n": numbers["react"], "kind": "jump", "say": "react 17.0.2 to 18.0.0, package.json:4 — 1 major version."},
        {"n": "small", "kind": "small raises", "say": "ms"},
    ]
    assert [row["name"] for row in answer["findings"]] == ["vue"]


@pytest.mark.parametrize("left", ["0", "4", "react", "1;x"])
def test_only_a_number_of_the_list_can_be_left(tmp_path, registry, left):  # noqa: F811
    repo = _node(tmp_path, ms="1.0.0", react="17.0.2", vue="2.7.0")
    _run(tmp_path, repo, registry, "look", "--ask", NPM, "--left", left, code=2)
    assert registry.server.connects == []


def test_a_left_one_that_is_current_now_says_so(tmp_path, registry):  # noqa: F811
    registry.npm("ms", "1.0.0")
    answer = _look(tmp_path, _node(tmp_path, ms="1.0.0"), registry, "--left", "1")
    assert answer["left"] == [{"n": 1, "kind": "current", "say": "ms 1.0.0, package.json:3"}]


def test_the_languages_get_a_line(tmp_path, registry):  # noqa: F811
    files = {".nvmrc": "v18.20.1\n", "api/.python-version": "3.13\n", "web/.node-version": "99\n"}
    repo = _project(tmp_path, **files)
    assert _read(tmp_path, repo)["commands"]["look"].endswith(f" look --ask {END}")
    registry.ends("nodejs", **{"24": False, "22": False, "18": "2025-04-30"})
    registry.ends("python", **{"3.13": False, "3.1": "2012-04-09"})
    answer = _look(tmp_path, repo, registry)
    assert answer["show"] == [
        "No package is named by this project.",
        "",
        "Without support",
        "1. Node 18.20.1, .nvmrc:1 — its line ended on 2025-04-30 (endoflife.date). Lines with support: 24, 22.",
        "",
        "Python 3.13, api/.python-version:1: no end reached (endoflife.date).",
        "Node 99, web/.node-version:1: endoflife.date doesn't list this line.",
    ]
    assert answer["findings"][0]["name"] == "18.20.1"
    assert answer["one_line"] == "1 without support (Node): `/claudna:audit deps` lists them."


@pytest.mark.parametrize(
    "version, later, says",
    [
        ("0.8.5", ("0.9.1", "0.10.0"), "2 steps that can break something: below 1.0 the second number counts."),
        ("0.9.1", ("1.0.0",), "1 step that can break something: below 1.0 the second number counts."),
        ("2023.7.22", ("2026.1.4",), "its versions are dates, so the number doesn't say whether it breaks something."),
    ],
)
def test_how_far_a_jump_goes(tmp_path, registry, version, later, says):  # noqa: F811
    registry.npm("ms", version, *later)
    answer = _look(tmp_path, _node(tmp_path, ms=version), registry)
    assert _numbered(answer) == [f"1. ms {version} to {later[-1]}, package.json:3 — {says}"]


def test_jumps_for_running_come_first_and_the_longest_of_them(tmp_path, registry):  # noqa: F811
    repo = _node(tmp_path, dev=("a",), a="1.0.0", b="1.0.0", c="1.0.0", d="2023.1.1")
    registry.npm("a", "1.0.0", "2.0.0", "3.0.0", "4.0.0")
    registry.npm("b", "1.0.0", "2.0.0")
    registry.npm("c", "1.0.0", "2.0.0", "3.0.0")
    registry.npm("d", "2023.1.1", "2024.1.1")
    lines = _numbered(_look(tmp_path, repo, registry))
    assert [line.split()[1] for line in lines] == ["c", "b", "d", "a"]


def test_a_marked_version_and_a_marked_package(tmp_path, registry):  # noqa: F811
    repo = _node(tmp_path, ms="2.0.0", vue="2.0.0", zod="1.0.0")
    (repo / "requirements.txt").write_text("idna==3.0\nrsa==1.0\nsix==1.0\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, env=_env(tmp_path), check=True)
    registry.npm("ms", "2.0.0", "2.0.1", "2.1.3", marked=("2.0.0", "2.1.3"))
    registry.npm("vue", "2.0.0", "3.0.0", marked=("2.0.0", "3.0.0"))
    registry.npm("zod", "1.0.0", "1.2.0", "2.0.0", marked=("1.0.0",))
    registry.pypi("idna", "3.0", "3.7", withdrawn=("3.0",))
    registry.pypi("rsa", "1.0", "1.1", status="archived")
    registry.pypi("six", "1.0", status="quarantined")
    lines = _numbered(_yes(tmp_path, repo, registry))
    assert [line.split(" — ")[1] for line in lines] == [
        "the registry marks this version as withdrawn. Newest without that mark: 3.7.",
        "the registry marks this version as deprecated. Newest without that mark: 2.0.1.",
        "the registry marks it as archived.",
        "the registry marks it as quarantined.",
        "the registry marks it as deprecated.",
        "the registry marks this version as deprecated. Newest without that mark: 2.0.0. Without a jump: 1.2.0.",
    ]


def test_the_newest_is_what_the_registry_names_as_such(tmp_path, registry):  # noqa: F811
    registry.npm("ms", "1.0.0", "1.1.0", "2.0.0", "3.0.0", latest="2.0.0")
    lines = _numbered(_look(tmp_path, _node(tmp_path, ms="1.0.0"), registry))
    assert lines[0].startswith("1. ms 1.0.0 to 2.0.0,")


def test_a_jump_names_the_small_raise_too(tmp_path, registry):  # noqa: F811
    registry.npm("ms", "1.0.0", "1.4.0", "2.0.0")
    answer = _look(tmp_path, _node(tmp_path, ms="1.0.0"), registry)
    assert _numbered(answer) == ["1. ms 1.0.0 to 2.0.0, package.json:3 — 1 major version. Without a jump: 1.4.0."]


def test_what_gives_no_answer_is_said_and_the_rest_goes_on(tmp_path, registry):  # noqa: F811
    repo = _node(tmp_path, ms="1.0.0", react="17.0.2", vue="1.0.0", zod="1.0.0")
    registry.npm("ms", "1.0.0", "2.0.0")
    registry.npm("react", "17.0.2")
    registry.npm("vue", "1.0.1")
    registry.says(f"{END}/api/v1/products/react", "{}")
    answer = _look(tmp_path, repo, registry)
    assert answer["show"] == [
        "4 packages named by this project, 1 of them current, 2 not looked at.",
        "",
        "Jumps that can break something",
        "1. ms 1.0.0 to 2.0.0, package.json:3 — 1 major version.",
        "",
        "Not looked at",
        "- vue: registry.npmjs.org has no such version. `npm outdated` answers for it.",
        "- zod: registry.npmjs.org has no such package. `npm outdated` answers for it.",
        TRUST,
        "",
        "For 1 package nobody names an end of support.",
        "Whether a line of react has ended isn't known: endoflife.date gave an answer that can't be read.",
        KNOWN_FAULTS,
    ]


def test_without_a_network_nothing_is_called_current(tmp_path, registry):  # noqa: F811
    registry.env["HTTPS_PROXY"] = "http://127.0.0.1:9"
    answer = _look(tmp_path, _node(tmp_path, **{f"p{n}": "1.0.0" for n in range(12)}), registry)
    assert answer["show"] == [
        "12 packages named by this project, none of them looked at.",
        "",
        "Not looked at",
        "- p0, p1, p10 and 9 more: registry.npmjs.org gave no answer. `npm outdated` answers for them.",
        TRUST,
        "",
        KNOWN_FAULTS,
    ]
    assert answer["one_line"] == "No package was looked at: registry.npmjs.org gave no answer."
    assert answer["findings"] == []


def test_the_one_line_says_where_the_names_are_asked_about(tmp_path, registry):  # noqa: F811
    repo = _project(tmp_path, **{"requirements.txt": "django==5.2\nflask==3.0.0\n"})
    assert _run(tmp_path, repo, registry, "look")["one_line"] == (
        "No package was looked at: no file names a source. `/claudna:audit deps` asks you about them first."
    )
    (repo / "requirements.txt").write_text("django==5.2\nrequests>=2\n")
    assert _run(tmp_path, repo, registry, "look")["one_line"] == (
        "No package was looked at. For some of them no file names a source: `/claudna:audit deps` asks you about those "
        "first."
    )
    assert registry.server.connects == []


def test_nothing_old(tmp_path, registry):  # noqa: F811
    registry.npm("ms", "1.0.0")
    answer = _look(tmp_path, _node(tmp_path, ms="1.0.0"), registry)
    assert answer["show"] == [
        "1 package named by this project, 1 of them current.",
        "",
        "For 1 package nobody names an end of support.",
        KNOWN_FAULTS,
    ]
    assert answer["one_line"] == "Nothing old among the packages looked at."


def test_no_package_at_all(tmp_path, registry):  # noqa: F811
    repo = _project(tmp_path, **{"README.md": "x\n"})
    read = _read(tmp_path, repo)
    assert "commands" not in read and read["next"].startswith("No package list was found")
    assert _run(tmp_path, repo, registry, "look")["show"] == ["No package is named by this project."]


def test_every_folder_gets_its_own_command(tmp_path, registry):  # noqa: F811
    files = {}
    for folder in ("apps/api", "apps/web"):
        root = {"dependencies": {"ms": "1", "zod": "1"} if folder == "apps/web" else {"ms": "1"}}
        installed = {f"node_modules/{name}": _npm(name, "1.0.0") for name in root["dependencies"]}
        files[f"{folder}/package.json"] = json.dumps(root, indent=2)
        files[f"{folder}/package-lock.json"] = _lock(root=root, **installed)
    files["tools/requirements.txt"] = "idna==3.0\n"
    repo = _project(tmp_path, **files)
    registry.npm("ms", "1.0.0", "1.1.0")
    registry.npm("zod", "1.0.0", "1.2.0")
    registry.pypi("idna", "3.0", "3.7")
    answer = _yes(tmp_path, repo, registry)
    assert _numbered(answer) == ["1. idna, ms, zod"]
    assert answer["raises"] == [
        "Not run, in apps/api: npm install -- 'ms@1.1.0'",
        "Not run, in apps/web: npm install -- 'ms@1.1.0' 'zod@1.2.0'",
        "To change in tools/requirements.txt: 'idna==3.7'",
    ]


def test_the_commands_of_the_other_managers(tmp_path, registry):  # noqa: F811
    index = "registry+https://github.com/rust-lang/crates.io-index"
    cargo = '[[package]]\nname = "shop"\nversion = "0.1.0"\ndependencies = [\n "serde",\n]\n\n'
    cargo += f'[[package]]\nname = "serde"\nversion = "1.0.0"\nsource = "{index}"\n'
    uv = '[[package]]\nname = "shop"\nversion = "0.1.0"\nsource = { virtual = "." }\ndependencies = [\n'
    uv += '    { name = "idna" },\n]\n\n[[package]]\nname = "idna"\nversion = "3.0"\n'
    uv += 'source = { registry = "https://pypi.org/simple" }\n'
    files = {"Cargo.lock": cargo, "Cargo.toml": '[dependencies]\nserde = "1"\n', "uv.lock": uv}
    files["pyproject.toml"] = 'dependencies = ["idna"]\n'
    registry.crate("se/rd/serde", "1.0.0", "1.0.9")
    registry.pypi("idna", "3.0", "3.7")
    answer = _look(tmp_path, _project(tmp_path, **files), registry)
    assert answer["raises"] == [
        "Not run: cargo update -- 'serde@1.0.0'",
        "Not run: uv lock --upgrade-package 'idna==3.7'",
    ]


def test_one_package_in_several_places_is_one_line(tmp_path, registry):  # noqa: F811
    files = {f"{folder}/go.mod": "module x.example/y\n\nrequire x.example/pay v1.0.0\n" for folder in "abc"}
    registry.go("x.example/pay", "v1.0.0")
    registry.go("x.example/pay/v2", "v2.0.0")
    answer = _yes(tmp_path, _project(tmp_path, **files), registry)
    assert _numbered(answer) == [
        "1. x.example/pay v1.0.0 to v2.0.0, a/go.mod:3 and 2 more places — 1 major version."
    ]


def test_only_a_host_of_the_fixed_list_can_be_asked(tmp_path, registry):  # noqa: F811
    repo = _node(tmp_path, ms="1.0.0")
    for hosts in ("elsewhere.example", f"{NPM},elsewhere.example", f"https://{NPM}", f"{NPM}:8443", ""):
        _run(tmp_path, repo, registry, "look", "--ask", hosts, code=2)
    assert registry.server.connects == []


def test_what_an_author_wrote_is_not_shown(tmp_path, registry):  # noqa: F811
    rows = {"1.0.0": {"deprecated": "see-this-text"}, "1.1.0; see-this-text": {}}
    registry.says(f"{NPM}/ms", {"versions": rows, "dist-tags": {"latest": "see-this-text"}, "x": "see-this-text"})
    answer = _look(tmp_path, _node(tmp_path, ms="1.0.0"), registry)
    assert "see-this-text" not in json.dumps(answer)
    assert _numbered(answer) == ["1. ms 1.0.0, package.json:3 — the registry marks it as deprecated."]


def test_the_look_writes_nothing_and_starts_git_alone(tmp_path, registry):  # noqa: F811
    repo = _node(tmp_path, ms="1.0.0")
    registry.npm("ms", "1.0.0", "1.1.0")
    (tmp_path / "bin").mkdir(exist_ok=True)
    for tool in ("npm", "node", "npx", "yarn", "pnpm", "pip", "uv", "cargo", "go", "curl", "claudron", "gh"):
        stub = tmp_path / "bin" / tool
        stub.write_text(f"#!/bin/sh\necho {tool} >> '{tmp_path}/started'\n")
        stub.chmod(0o755)
    before = {str(path) for top in (repo, tmp_path / "home") for path in top.rglob("*")}
    assert len(_numbered(_look(tmp_path, repo, registry))) == 1
    assert {str(path) for top in (repo, tmp_path / "home") for path in top.rglob("*")} == before
    assert not (tmp_path / "started").exists()


def test_the_closing_takes_the_findings_as_they_are(tmp_path, registry):  # noqa: F811
    repo = _node(tmp_path, ms="1.0.0", react="17.0.2")
    registry.npm("ms", "1.0.0", "1.1.0")
    registry.npm("react", "17.0.2", "18.0.0")
    folder = tmp_path / "scratch"
    folder.mkdir()
    findings = {"findings": _look(tmp_path, repo, registry)["findings"]}
    (folder / "findings.json").write_text(json.dumps(findings))
    command = [sys.executable, "-B", str(SCRIPT.with_name("audit_list.py")), "page", "--lens", "deps"]
    command += ["--folder", str(folder), "--place", "documentation"]
    done = subprocess.run(command, cwd=repo, env=_env(tmp_path), capture_output=True, text=True)
    answer = json.loads(done.stdout)
    assert done.returncode == 0 and "error" not in answer, done.stdout + done.stderr
    assert any("react" in line for line in answer["show"]) and "keep" in answer


def test_a_module_without_a_tagged_version_is_not_looked_at(tmp_path, registry):  # noqa: F811
    registry.go("x.example/exp")
    registry.go("x.example/pay", "v1.0.0")
    lines = ["module x.example/y", "", "require x.example/exp v0.0.0-20240102150405-0123456789ab"]
    repo = _project(tmp_path, **{"go.mod": "\n".join([*lines, "require x.example/pay v1.0.0"]) + "\n"})
    answer = _yes(tmp_path, repo, registry)
    assert answer["show"][0] == "2 packages named by this project, 1 of them current, 1 not looked at."
    assert "- x.example/exp: proxy.golang.org lists no tagged version. `go list -m -u all` answers for it." in (
        answer["show"]
    )
    assert answer["one_line"] == "Nothing old among the packages looked at. Not everything was looked at."


def test_the_one_line_says_that_an_end_of_support_is_not_known(tmp_path, registry):  # noqa: F811
    root = {"dependencies": {"express": "^5"}}
    lock = _lock(root=root, **{"node_modules/express": _npm("express", "5.2.1")})
    registry.npm("express", "5.2.1")
    repo = _project(tmp_path, **{"package-lock.json": lock, "package.json": json.dumps(root), ".nvmrc": "22\n"})
    answer = _look(tmp_path, repo, registry)
    unknown = [line for line in answer["show"] if line.startswith("Whether a line of Node or express has ended")]
    assert len(unknown) == 1
    assert answer["one_line"] == f"Nothing old among the packages looked at. {unknown[0]}"


def test_the_list_says_when_only_one_folder_was_read(tmp_path, registry):  # noqa: F811
    folder = tmp_path / "plain"
    _write(folder, "go.mod", "module x.example/y\n\nrequire x.example/pay v1.0.0\n")
    registry.go("x.example/pay", "v1.0.0")
    said = "This folder isn't under Git, so only its own files were read."
    assert said in _yes(tmp_path, folder, registry)["show"]
    repo = _project(tmp_path, **{"go.mod": "module x.example/y\n\nrequire x.example/pay v1.0.0\n"})
    assert said not in _yes(tmp_path, repo, registry)["show"]


def test_a_version_range_written_like_a_version(tmp_path, registry):  # noqa: F811
    registry.pypi("idna", "3.4")
    repo = _project(tmp_path, **{"requirements.txt": "acme-stock==1.2.*\nidna==3.4\n"})
    answer = _yes(tmp_path, repo, registry)
    assert "- 1 package: a name or version out of the registry's form." in answer["show"]
    assert TRUST not in answer["show"]
