"""The packages a project names, as its lock files say: `scripts/deps.py`."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_first_map import _env, _git, _repo, _write

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "deps.py"
sys.path.insert(0, str(SCRIPT.parent))
NPM = "https://registry.npmjs.org"
CRATES = "registry+https://github.com/rust-lang/crates.io-index"
PYPI = '{ registry = "https://pypi.org/simple" }'


def _read(tmp_path: Path, folder: Path, code: int = 0) -> dict:
    command = [sys.executable, "-B", str(SCRIPT), "read"]
    done = subprocess.run(command, cwd=folder, env=_env(tmp_path), capture_output=True, text=True)
    assert done.returncode == code, done.stdout + done.stderr
    return json.loads(done.stdout)


def _project(tmp_path: Path, **files: str) -> Path:
    """A repository with these files; `__` in a name stands for a slash, and a key can be given as it is."""
    repo = _repo(tmp_path)
    for name, text in files.items():
        _write(repo, name, text)
    _git(tmp_path, repo, "add", "-A")
    _git(tmp_path, repo, "commit", "-qm", "shop")
    return repo


def _lock(**packages: dict) -> str:
    """A `package-lock.json` as npm 7 and later write it. `root` is the project's own entry."""
    root = packages.pop("root")
    return json.dumps({"name": "shop", "lockfileVersion": 3, "packages": {"": root} | packages}, indent=2)


def _npm(name: str, version: str, **more) -> dict:
    return {"version": version, "resolved": f"{NPM}/{name}/-/{name.split('/')[-1]}-{version}.tgz"} | more


def _rows(answer: dict) -> list[tuple]:
    return [(row["registry"], row["name"], row["version"]) for row in answer["packages"]]


def _left_out(answer: dict, what: str) -> dict:
    found = [row for row in answer["not_looked_at"] if row["what"] == what]
    assert len(found) == 1, answer["not_looked_at"]
    return found[0]


def _node(tmp_path: Path, **installed: dict) -> dict:
    """What is read of a project that names these npm packages."""
    names = {name: "^1.0.0" for name in installed}
    lock = _lock(root={"dependencies": names}, **{f"node_modules/{name}": row for name, row in installed.items()})
    manifest = json.dumps({"dependencies": names}, indent=2)
    return _read(tmp_path, _project(tmp_path, **{"package.json": manifest, "package-lock.json": lock}))


def test_npm_names_what_the_project_names_and_counts_the_rest(tmp_path):
    manifest = '{\n  "dependencies": {\n    "react": "^17.0.0"\n  },\n  "devDependencies": {\n    "jest": "^29"\n  }\n}\n'
    root = {"dependencies": {"react": "^17.0.0"}, "devDependencies": {"jest": "^29"}}
    installed = {
        "node_modules/react": _npm("react", "17.0.2"),
        "node_modules/jest": _npm("jest", "29.7.0", dev=True),
        "node_modules/object-assign": _npm("object-assign", "4.1.1"),
    }
    repo = _project(tmp_path, **{"package.json": manifest, "package-lock.json": _lock(root=root, **installed)})
    answer = _read(tmp_path, repo)
    assert answer["read"] == ["package-lock.json"]
    assert [row.pop("n") for row in answer["packages"]] == [1, 2]
    assert answer["packages"] == [
        {"registry": "npm", "name": "jest", "version": "29.7.0", "at": ["package.json:6"], "development": True},
        {"registry": "npm", "name": "react", "version": "17.0.2", "at": ["package.json:3"], "development": False},
    ]
    assert (answer["named"], answer["brought_along"]) == (2, 1)
    assert (answer["not_looked_at"], answer["source_unknown"]) == ([], [])


def test_npm_workspaces_get_the_version_nearest_to_them(tmp_path):
    lock = _lock(
        root={"workspaces": ["apps/web", "apps/api"]},
        **{
            "apps/web": {"dependencies": {"ms": "^2", "@shop/api": "*"}},
            "apps/api": {"dependencies": {"ms": "^1"}},
            "apps/api/node_modules/ms": _npm("ms", "1.0.0"),
            "node_modules/ms": _npm("ms", "2.0.0"),
            "node_modules/@shop/api": {"resolved": "apps/api", "link": True},
        },
    )
    answer = _read(tmp_path, _project(tmp_path, **{"package-lock.json": lock, "apps/web/package.json": '{"x": 1}\n'}))
    assert _rows(answer) == [("npm", "ms", "1.0.0"), ("npm", "ms", "2.0.0")]
    assert (answer["named"], answer["brought_along"]) == (2, 0)


def test_an_older_npm_lock_file_takes_the_names_from_package_json(tmp_path):
    old = {"lockfileVersion": 1, "dependencies": {"ms": _npm("ms", "2.0.0"), "is-number": _npm("is-number", "3.0.0")}}
    files = {"web/package.json": '{"dependencies": {"ms": "2.0.0"}}', "web/package-lock.json": json.dumps(old)}
    answer = _read(tmp_path, _project(tmp_path, **files))
    assert _rows(answer) == [("npm", "ms", "2.0.0")]
    assert (answer["packages"][0]["at"], answer["brought_along"]) == (["web/package.json:1"], 1)


def test_a_package_under_another_name_is_the_real_one(tmp_path):
    answer = _node(tmp_path, old_ms=_npm("ms", "2.0.0") | {"name": "ms"})
    assert _rows(answer) == [("npm", "ms", "2.0.0")]


@pytest.mark.parametrize(
    ("resolved", "why"),
    [
        ("https://npm.shop.example/ui/-/ui-1.0.0.tgz", "from another address than the public registry"),
        (f"{NPM}.shop.example/ui/-/ui-1.0.0.tgz", "from another address than the public registry"),
        (f"{NPM}@shop.example/ui/-/ui-1.0.0.tgz", "from another address than the public registry"),
        ("http://registry.npmjs.org/ui/-/ui-1.0.0.tgz", "from another address than the public registry"),
        ("git+ssh://git@github.com/shop/ui.git#1234567", "from Git"),
        ("file:../ui", "from a folder or a file"),
    ],
)
def test_a_package_from_elsewhere_is_not_looked_at(tmp_path, resolved, why):
    answer = _node(tmp_path, ui={"version": "1.0.0", "resolved": resolved}, ms=_npm("ms", "2.0.0"))
    assert _rows(answer) == [("npm", "ms", "2.0.0")]
    assert _left_out(answer, "ui") == {"what": "ui", "why": why, "at": "package.json:3", "command": ""}
    assert "shop.example" not in json.dumps(answer) and "git@" not in json.dumps(answer)
    assert answer["named"] == 2


def test_a_package_without_a_source_is_named_apart(tmp_path):
    answer = _node(tmp_path, ui={"version": "1.0.0"}, ms=_npm("ms", "2.0.0"))
    assert _rows(answer) == [("npm", "ms", "2.0.0")]
    row = {"registry": "npm", "name": "ui", "version": "1.0.0", "at": ["package.json:3"], "development": False}
    assert answer["source_unknown"] == [{"n": 1} | row] and answer["packages"][0]["n"] == 2


def test_cargo_names_what_its_own_packages_use(tmp_path):
    lock = f"""version = 4

[[package]]
name = "log"
version = "0.4.20"
source = "{CRATES}"
checksum = "00"

[[package]]
name = "rand"
version = "0.7.3"
source = "{CRATES}"
dependencies = [
 "log",
]

[[package]]
name = "rand"
version = "0.8.5"
source = "{CRATES}"

[[package]]
name = "shop"
version = "0.1.0"
dependencies = [
 "ledger",
 "rand 0.8.5",
 "shop-core",
]

[[package]]
name = "shop-core"
version = "0.1.0"

[[package]]
name = "ledger"
version = "1.0.0"
source = "git+https://github.com/shop/ledger#1234567"
"""
    files = {"Cargo.lock": lock, "Cargo.toml": '[package]\nname = "shop"\n\n[dependencies]\nrand = "0.8"\n'}
    answer = _read(tmp_path, _project(tmp_path, **files))
    assert _rows(answer) == [("crates.io", "rand", "0.8.5")]
    assert answer["packages"][0]["at"] == ["Cargo.toml:5"]
    assert _left_out(answer, "ledger")["why"] == "from Git"
    assert (answer["named"], answer["brought_along"]) == (2, 2)


def test_uv_names_what_the_project_and_its_groups_use(tmp_path):
    lock = f"""version = 1
requires-python = ">=3.11"

[[package]]
name = "idna"
version = "3.4"
source = {PYPI}
sdist = {{ url = "https://files.pythonhosted.org/idna-3.4.tar.gz", hash = "sha256:00" }}

[[package]]
name = "ruff"
version = "0.6.2"
source = {PYPI}

[[package]]
name = "ledger"
version = "1.0.0"
source = {{ registry = "https://pypi.shop.example/simple" }}
dependencies = [
    {{ name = "sniffio" }},
]

[[package]]
name = "shop"
version = "1.0.0"
source = {{ virtual = "." }}
dependencies = [
    {{ name = "idna" }},
    {{ name = "ledger" }},
]

[package.dev-dependencies]
dev = [
    {{ name = "ruff" }},
]

[package.metadata]
requires-dist = [{{ name = "sniffio", specifier = "==1" }}]

[[package]]
name = "sniffio"
version = "1.0.0"
source = {PYPI}
"""
    manifest = '[project]\nname = "shop"\ndependencies = [\n  "idna==3.4",\n  "ledger",\n]\n\n[dependency-groups]\n'
    answer = _read(tmp_path, _project(tmp_path, **{"uv.lock": lock, "pyproject.toml": manifest + 'dev = ["ruff"]\n'}))
    assert _rows(answer) == [("pypi", "idna", "3.4"), ("pypi", "ruff", "0.6.2")]
    assert [(row["at"], row["development"]) for row in answer["packages"]] == [
        (["pyproject.toml:4"], False),
        (["pyproject.toml:9"], True),
    ]
    assert _left_out(answer, "ledger")["why"] == "from another address than the public registry"
    assert (answer["named"], answer["brought_along"]) == (3, 1)


@pytest.mark.parametrize("written", ["typing-extensions", "typing_extensions", "typing.extensions"])
def test_a_python_name_is_found_as_the_project_writes_it(tmp_path, written):
    entry = '[[package]]\nname = "{}"\nversion = "{}"\nsource = {}\n'
    lock = entry.format("typing-extensions", "4.12.0", PYPI) + entry.format("shop", "1", '{ virtual = "." }')
    lock += 'dependencies = [\n    { name = "typing-extensions" },\n]\n'
    manifest = f'[project]\ndependencies = [\n  "typing",\n  "{written}>=4",\n]\n'
    answer = _read(tmp_path, _project(tmp_path, **{"uv.lock": lock, "pyproject.toml": manifest}))
    assert answer["packages"][0]["at"] == ["pyproject.toml:4"]


def test_a_long_package_name_is_found_where_the_project_writes_it(tmp_path):
    name = "shop" + "-" * 40 + "tools"
    entry = '[[package]]\nname = "{}"\nversion = "{}"\nsource = {}\n'
    lock = entry.format(name, "4.12.0", PYPI) + entry.format("shop", "1", '{ virtual = "." }')
    lock += f'dependencies = [\n    {{ name = "{name}" }},\n]\n'
    manifest = f'[project]\ndependencies = [\n  "{name}-more",\n  "shop-tools>=4",\n]\n'
    repo = _project(tmp_path, **{"uv.lock": lock, "pyproject.toml": manifest})
    command = [sys.executable, "-B", str(SCRIPT), "read"]
    done = subprocess.run(command, cwd=repo, env=_env(tmp_path), capture_output=True, text=True, timeout=20)
    assert json.loads(done.stdout)["packages"][0]["at"] == ["pyproject.toml:4"], done.stderr


def test_go_names_its_direct_modules_and_says_that_their_source_is_unknown(tmp_path):
    text = """module example.com/shop

go 1.22

require github.com/Shop/one v1.2.0 // pinned

require (
\tgithub.com/gin-gonic/gin v1.7.7
\tgolang.org/x/text v0.3.0 // indirect
\texample.com/ledger v1.0.0
)

replace example.com/ledger => ../ledger
"""
    answer = _read(tmp_path, _project(tmp_path, **{"go.mod": text}))
    assert answer["packages"] == []
    assert [(row["registry"], row["name"], row["version"], row["at"]) for row in answer["source_unknown"]] == [
        ("go", "github.com/Shop/one", "v1.2.0", ["go.mod:5"]),
        ("go", "github.com/gin-gonic/gin", "v1.7.7", ["go.mod:8"]),
    ]
    assert _left_out(answer, "example.com/ledger")["why"] == "the project puts something else there"
    assert (answer["named"], answer["brought_along"]) == (3, 1)


def test_pinned_requirements_are_read_and_the_others_named(tmp_path):
    text = """# what the shop needs
-r base.txt
Django==3.2.25 ; python_version >= "3.8"
requests[socks]==2.31.0 \\
    --hash=sha256:00
idna>=3
ledger @ https://shop.example/ledger.whl
./local
"""
    files = {"api/requirements.txt": text, "api/requirements-dev.txt": "ruff==0.6.2\n"}
    answer = _read(tmp_path, _project(tmp_path, **files))
    assert [(row["name"], row["version"], row["at"], row["development"]) for row in answer["source_unknown"]] == [
        ("django", "3.2.25", ["api/requirements.txt:3"], False),
        ("requests", "2.31.0", ["api/requirements.txt:4"], False),
        ("ruff", "0.6.2", ["api/requirements-dev.txt:1"], True),
    ]
    assert _left_out(answer, "idna")["why"] == "no file says which version is in use"
    assert _left_out(answer, "ledger")["why"] == "from another address than the public registry"
    assert _left_out(answer, "line 8 of api/requirements.txt")["why"] == "from a folder or a file"
    assert answer["named"] == 6


def test_requirements_with_an_address_of_their_own_are_not_looked_at(tmp_path):
    text = "--extra-index-url https://pip.shop.example/simple\nidna==3.4\n"
    answer = _read(tmp_path, _project(tmp_path, **{"requirements.txt": text}))
    assert answer["source_unknown"] == []
    assert _left_out(answer, "idna")["why"] == "the file doesn't say which address a package comes from"
    assert "shop.example" not in json.dumps(answer)


def test_lines_of_a_requirements_file_with_an_address_are_named(tmp_path):
    lines = [
        "-e .[dev]",
        "-e git+https://token@git.shop.example/acme/ledger.git@v2#egg=acme-ledger",
        "git+https://git.shop.example/acme/tools.git",
        "https://files.shop.example/acme_mail-1.0-py3-none-any.whl",
        "--editable=libs/pay",
        "./libs/stock",
        "libs/acme_box-1.0.tar.gz",
        "acme-pin @ git+https://git.shop.example/acme/pin.git",
        "./",
        "-e file:.",
        "-r more.txt",
    ]
    answer = _read(tmp_path, _project(tmp_path, **{"requirements.txt": "\n".join(lines) + "\n"}))
    assert [(row["what"], row["why"], row["command"]) for row in answer["not_looked_at"]] == [
        ("more.txt", "this look doesn't read such a file", ""),
        ("acme-ledger", "from Git", ""),
        ("line 3 of requirements.txt", "from Git", ""),
        ("line 4 of requirements.txt", "from another address than the public registry", ""),
        ("line 5 of requirements.txt", "from a folder or a file", ""),
        ("line 6 of requirements.txt", "from a folder or a file", ""),
        ("line 7 of requirements.txt", "from a folder or a file", ""),
        ("acme-pin", "from Git", ""),
    ]
    assert answer["named"] == 7
    assert "shop.example" not in json.dumps(answer) and "token" not in json.dumps(answer)


def test_a_line_out_of_form_is_counted(tmp_path):
    lines = [chr(0xFEFF) + "idna==3.4", "${ACME_BOX}", "", "# a word"]
    answer = _read(tmp_path, _project(tmp_path, **{"requirements.txt": "\n".join(lines) + "\n"}))
    assert [(row["name"], row["at"]) for row in answer["source_unknown"]] == [("idna", ["requirements.txt:1"])]
    assert _left_out(answer, "1 package")["why"] == "a name or version out of the registry's form"
    assert answer["named"] == 2


def test_a_further_file_of_a_requirements_file_is_named(tmp_path):
    lines = ["-r base.txt", "--constraint=../limits/constraints.txt", "-c https://token@files.shop.example/limits.txt"]
    lines += ["-r requirements-dev.txt", "-rbase.txt", "--require-hashes", "-r 'more lists.txt'", "idna==3.4"]
    files = {"api/requirements.txt": "\n".join(lines) + "\n", "api/requirements-dev.txt": "six==1.16.0\n"}
    answer = _read(tmp_path, _project(tmp_path, **files, **{"api/base.txt": "flask==3.0.0\n"}))
    assert [(row["what"], row["why"], row["command"]) for row in answer["not_looked_at"]] == [
        ("api/base.txt", "this look doesn't read such a file", ""),
        ("limits/constraints.txt", "this look doesn't read such a file", ""),
        ("line 3 of api/requirements.txt", "this look doesn't read such a file", ""),
        ("api/more lists.txt", "this look doesn't read such a file", ""),
    ]
    assert answer["named"] == 2 and "shop.example" not in json.dumps(answer)


def _locked(name: str, version: str, source: str = "https://pypi.org/simple") -> str:
    return f'[[package]]\nname = "{name}"\nversion = "{version}"\nsource = {{ registry = "{source}" }}\n\n'


def test_a_lock_file_answers_for_the_requirements_written_from_it(tmp_path):
    shop = '[[package]]\nname = "shop"\nversion = "0.1.0"\nsource = { virtual = "." }\ndependencies = [\n'
    shop += '    { name = "idna" },\n    { name = "ledger" },\n]\n'
    own = "https://pip.shop.example/simple"
    lock = _locked("idna", "3.4") + _locked("six", "1.16.0") + _locked("ledger", "1.0", own) + _locked("box", "2", own)
    lines = ["idna==3.4", "six==1.16.0", "ledger==1.0", "box==3", "ms==1.0", "six==1.15.0"]
    files = {"uv.lock": lock + shop, "pyproject.toml": '[project]\ndependencies = ["idna", "ledger"]\n'}
    answer = _read(tmp_path, _project(tmp_path, **files, **{"requirements.txt": "\n".join(lines) + "\n"}))
    assert [row["name"] for row in answer["source_unknown"]] == ["ms"]
    assert [(row["name"], row["version"], row["at"]) for row in answer["packages"]] == [
        ("idna", "3.4", ["pyproject.toml:2", "requirements.txt:1"]),
        ("six", "1.15.0", ["requirements.txt:6"]),
    ]
    assert [(row["what"], row["why"]) for row in answer["not_looked_at"]] == [
        ("ledger", "from another address than the public registry"),
        ("box", "from another address than the public registry"),
    ]
    assert answer["named"] == 5


def test_a_lock_file_answers_only_for_its_folder_and_those_below(tmp_path):
    shop = '[[package]]\nname = "shop"\nversion = "0.1.0"\nsource = { virtual = "." }\n'
    files = {"shop/uv.lock": _locked("idna", "3.4") + shop, "shop/pyproject.toml": '[project]\nname = "shop"\n'}
    files |= {"shop/requirements/dev.txt": "idna==3.4\n", "jobs/requirements.txt": "idna==3.4\n"}
    answer = _read(tmp_path, _project(tmp_path, **files))
    assert [(row["name"], row["at"]) for row in answer["source_unknown"]] == [("idna", ["jobs/requirements.txt:1"])]
    assert answer["packages"] == [] and answer["not_looked_at"] == []


@pytest.mark.parametrize("name", ["a b", "../ui", "-ui", "ui@2", "ui;x", "'ui'", "UI", "\u00fci", "@shop", "@a/b/c", "u" * 215])
def test_a_name_out_of_form_is_only_counted(tmp_path, name):
    answer = _node(tmp_path, **{name: _npm("ui", "1.0.0"), "ms": _npm("ms", "2.0.0")})
    assert _rows(answer) == [("npm", "ms", "2.0.0")]
    row = _left_out(answer, "1 package")
    assert row["why"] == "a name or version out of the registry's form"
    assert name not in json.dumps(answer, ensure_ascii=False).replace("package.json", "")


@pytest.mark.parametrize("version", ["latest", "1.0; x", "$1", "1.0 1.1", "1" * 65, "-1.0", "\u0661.0", 1, None])
def test_a_version_out_of_form_is_only_counted(tmp_path, version):
    answer = _node(tmp_path, ui=_npm("ui", "1.0.0") | {"version": version}, ms=_npm("ms", "2.0.0"))
    assert _rows(answer) == [("npm", "ms", "2.0.0")]
    assert _left_out(answer, "1 package")["at"] == "package.json"


@pytest.mark.parametrize(
    ("lock", "command"),
    [
        ("pnpm-lock.yaml", "pnpm outdated"),
        ("yarn.lock", "yarn outdated"),
        ("bun.lock", "bun outdated"),
        ("poetry.lock", "poetry show --outdated"),
        ("Pipfile.lock", "pipenv update --outdated"),
        ("Gemfile.lock", "bundle outdated"),
        ("composer.lock", "composer outdated"),
    ],
)
def test_a_lock_file_it_does_not_read_is_named_with_the_command(tmp_path, lock, command):
    answer = _read(tmp_path, _project(tmp_path, **{f"web/{lock}": "x\n", "web/package.json": "{}\n"}))
    assert _left_out(answer, f"web/{lock}") == {
        "what": f"web/{lock}",
        "why": "this look doesn't read such a file",
        "at": f"web/{lock}",
        "command": command,
    }
    assert answer["named"] == 0


def test_a_project_without_a_lock_file_is_named(tmp_path):
    files = {
        "package.json": '{"dependencies": {"ms": "^2"}}',
        "core/Cargo.toml": '[dependencies]\nrand = "0.8"\n',
        "api/pyproject.toml": '[project]\ndependencies = ["idna"]\n',
        "tool/pyproject.toml": "[tool.ruff]\nline-length = 120\n",
        "docs/package.json": '{"private": true}',
    }
    answer = _read(tmp_path, _project(tmp_path, **files))
    assert [(row["what"], row["why"], row["command"]) for row in answer["not_looked_at"]] == [
        ("api/pyproject.toml", "no file says which versions are in use", ""),
        ("core/Cargo.toml", "no file says which versions are in use", ""),
        ("package.json", "no file says which versions are in use", ""),
    ]


def test_a_name_out_of_form_from_another_address(tmp_path):
    root = {"dependencies": {"Acme Stock": "^1", "ms": "^2"}}
    stock = {"version": "1.0.0", "resolved": "https://npm.shop.example/stock/-/stock-1.0.0.tgz"}
    lock = _lock(root=root, **{"node_modules/Acme Stock": stock, "node_modules/ms": {"version": "2.0.0 beta"}})
    answer = _read(tmp_path, _project(tmp_path, **{"package-lock.json": lock, "package.json": json.dumps(root)}))
    assert [(row["what"], row["command"]) for row in answer["not_looked_at"]] == [("2 packages", "")]


@pytest.mark.parametrize(
    ("version", "why"),
    [
        ("git+ssh://git@git.shop.example/acme/pay.git#1f2e3d", "from Git"),
        ("github:acme/pay#1f2e3d", "from Git"),
        ("file:../pay", "from a folder or a file"),
        ("https://files.shop.example/pay-1.0.0.tgz", "from another address than the public registry"),
    ],
)
def test_an_old_lock_file_with_an_address_in_place_of_a_version(tmp_path, version, why):
    lock = json.dumps({"lockfileVersion": 1, "dependencies": {"pay": {"version": version}, "ms": _npm("ms", "2.0.0")}})
    manifest = '{"dependencies": {"pay": "*", "ms": "^2"}}'
    answer = _read(tmp_path, _project(tmp_path, **{"package-lock.json": lock, "package.json": manifest}))
    assert [(row["what"], row["why"], row["command"]) for row in answer["not_looked_at"]] == [("pay", why, "")]
    assert _rows(answer) == [("npm", "ms", "2.0.0")]


def test_several_managers_make_one_list(tmp_path):
    def lock(version: str) -> str:
        installed = {"node_modules/ms": _npm("ms", version)}
        return _lock(root={"dependencies": {"ms": "^2"}}, **installed)

    manifest = '{\n  "dependencies": {"ms": "^2"}\n}\n'
    files = {f"{at}/package.json": manifest for at in ("a", "b", "c")}
    files |= {"a/package-lock.json": lock("2.0.0"), "b/package-lock.json": lock("2.0.0")}
    files |= {"c/package-lock.json": lock("2.1.3"), "go.mod": "module x.example/y\n\nrequire x.example/z v1.0.0\n"}
    answer = _read(tmp_path, _project(tmp_path, **files))
    assert [(row["version"], row["at"]) for row in answer["packages"]] == [
        ("2.0.0", ["a/package.json:2", "b/package.json:2"]),
        ("2.1.3", ["c/package.json:2"]),
    ]
    assert answer["named"] == 3


@pytest.mark.parametrize("text", ["{", "[]", '{"packages": 1}', '{"packages": {"": {"dependencies": ["ms"]}}}', ""])
def test_a_lock_file_that_cannot_be_read_stops_nothing(tmp_path, text):
    files = {"a/package-lock.json": text, "b/go.mod": "module x.example/y\n\nrequire x.example/z v1.0.0\n"}
    answer = _read(tmp_path, _project(tmp_path, **files))
    assert [row["name"] for row in answer["source_unknown"]] == ["x.example/z"]
    assert _left_out(answer, "a/package-lock.json")["why"] == "the file can't be read"


def test_installed_packages_are_no_projects(tmp_path):
    installed = {
        f"{at}/package-lock.json": _lock(root={"dependencies": {"ms": "1"}}, **{"node_modules/ms": _npm("ms", "1.0.0")})
        for at in ("node_modules/ui", "vendor/ui", ".venv/ui")
    }
    answer = _read(tmp_path, _project(tmp_path, **installed))
    assert (answer["read"], answer["named"], answer["not_looked_at"]) == ([], 0, [])
    assert answer["next"].startswith("No package list")


def test_the_languages_that_the_project_pins(tmp_path):
    files = {".nvmrc": "v20.11.1\n", ".python-version": "3.9\n3.12\n", "web/.node-version": "lts/iron\n"}
    answer = _read(tmp_path, _project(tmp_path, **files))
    assert answer["languages"] == [
        {"n": 1, "name": "nodejs", "version": "20.11.1", "at": [".nvmrc:1"]},
        {"n": 2, "name": "python", "version": "3.9", "at": [".python-version:1"]},
    ]


def test_a_folder_outside_git_is_read_too(tmp_path):
    folder = tmp_path / "plain"
    _write(folder, "go.mod", "module x.example/y\n\nrequire x.example/z v1.0.0\n")
    _write(folder, "deeper/go.mod", "module x.example/y\n\nrequire x.example/w v1.0.0\n")
    _write(tmp_path, "elsewhere.txt", "idna==3.4\n")
    (folder / "requirements.txt").symlink_to(tmp_path / "elsewhere.txt")
    answer = _read(tmp_path, folder)
    assert [row["name"] for row in answer["source_unknown"]] == ["x.example/z"]
    assert answer["only_this_folder"] is True


def test_a_folder_outside_git_without_a_list_says_what_was_read(tmp_path):
    _write(tmp_path / "plain", "deeper/go.mod", "module x.example/y\n\nrequire x.example/w v1.0.0\n")
    assert _read(tmp_path, tmp_path / "plain")["next"] == (
        "No package list was found in this project. This folder isn't under Git, so only its own files were read. Say "
        "so: there is nothing to look at."
    )


def test_it_starts_git_alone_and_writes_nothing(tmp_path):
    lock = _lock(root={"dependencies": {"ms": "1"}}, **{"node_modules/ms": _npm("ms", "1.0.0")})
    files = {"package-lock.json": lock, "package.json": "{}\n", "go.mod": "module x.example/y\n", "yarn.lock": "x\n"}
    repo = _project(tmp_path, **files)
    started = tmp_path / "started"
    (tmp_path / "bin").mkdir(exist_ok=True)
    for tool in ("npm", "node", "npx", "yarn", "pnpm", "pip", "pip3", "uv", "cargo", "go", "curl"):
        stub = tmp_path / "bin" / tool
        stub.write_text(f"#!/bin/sh\necho {tool} >> '{started}'\n")
        stub.chmod(0o755)

    def state() -> dict:
        found = [path for top in (repo, tmp_path / "home") for path in top.rglob("*") if path.is_file()]
        return {str(path): (path.stat().st_mtime_ns, path.read_bytes()) for path in found}

    before = state()
    assert _read(tmp_path, repo)["named"] == 1
    assert state() == before and not started.exists()


@pytest.mark.parametrize(
    ("version", "offered", "small", "jump", "lines"),
    [
        ("17.0.2", ["16.9.0", "17.0.2"], None, None, 0),
        ("2.0.0", ["2.0.0", "2.1.3", "2.1.1"], "2.1.3", None, 0),
        ("17.0.1", ["17.0.2", "18.3.1", "19.0.0", "19.1.0"], "17.0.2", "19.1.0", 2),
        ("2.9.0", ["2.10.0"], "2.10.0", None, 0),
        ("0.3.1", ["0.3.4", "0.4.0"], "0.3.4", "0.4.0", 1),
        ("0.9.0", ["1.0.0"], None, "1.0.0", 1),
        ("1.0.0", ["2.0.0-rc.1", "2.0.0b1", "1.1.0.dev1"], None, None, 0),
        ("2.0.0-rc.1", ["2.0.0"], "2.0.0", None, 0),
        ("1.2", ["1.2.0", "1.2.post1"], "1.2.post1", None, 0),
        ("v1.7.7", ["v1.9.1", "v1.10.0"], "v1.10.0", None, 0),
        ("1.0.0", ["1.0.0+build5", "nightly", "1.0.1; x"], None, None, 0),
    ],
)
def test_small_raises_and_jumps(version, offered, small, jump, lines):
    from deps import raises

    assert raises(version, offered) == {"small": small, "jump": jump, "lines": lines}


def test_the_script_runs_on_the_oldest_python_it_must():
    text = SCRIPT.read_text()
    assert "tomllib" not in text and "import yaml" not in text
    assert os.access(SCRIPT, os.R_OK)
