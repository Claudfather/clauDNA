#!/usr/bin/env python3
"""Which packages a project names, which of them are old, and what of that matters.

`/claudna:audit deps` runs it in the project:

- `read` reads the lock files that Git knows, and says which packages the project names, in which version, and
  from where. It gives the command for the look, with the registries that it will ask.
- `look` asks those registries (`registries.py`) and sorts the packages: without support, a jump that can break
  something, a small raise, current.

It installs nothing, writes nothing and starts no program but Git. Names and versions in those files are data: one
that isn't in its registry's form is counted and not shown.

It prints one JSON object.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import sys
import textwrap
from posixpath import basename, dirname, join, normpath

from audit_list import Files
from first_map import one_line, this_project
from registries import HOSTS, VERSION, ask

LARGEST = 50_000_000  # bytes of a lock file
# What a registry takes as a name. Anything else isn't shown and isn't asked for.
NAMES = {
    "npm": re.compile(r"(?:@[a-z0-9~][a-z0-9._~-]*/)?[a-z0-9~][a-z0-9._~-]*"),
    "pypi": re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"),
    "crates.io": re.compile(r"[A-Za-z][A-Za-z0-9_-]*"),
    "go": re.compile(r"[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)+(?:/[A-Za-z0-9_~-][A-Za-z0-9._~-]*)*"),
}
COMMANDS = {
    "npm": "npm outdated",
    "pypi": "pip list --outdated",
    "crates.io": "cargo update --dry-run",
    "go": "go list -m -u all",
}
# Lock files that need a reader of their own, each with the command that answers for it.
NOT_READ = {
    "pnpm-lock.yaml": ("npm", "pnpm outdated"),
    "yarn.lock": ("npm", "yarn outdated"),
    "bun.lock": ("npm", "bun outdated"),
    "bun.lockb": ("npm", "bun outdated"),
    "poetry.lock": ("pypi", "poetry show --outdated"),
    "pdm.lock": ("pypi", "pdm outdated"),
    "Pipfile.lock": ("pypi", "pipenv update --outdated"),
    "Gemfile.lock": ("rubygems", "bundle outdated"),
    "composer.lock": ("packagist", "composer outdated"),
}
LOCKS = {
    "package.json": ("npm", {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb"}),
    "Cargo.toml": ("crates.io", {"Cargo.lock"}),
    "pyproject.toml": ("pypi", {"uv.lock", "poetry.lock", "pdm.lock", "requirements.txt"}),
}
NAMES_SOME = {
    "package.json": re.compile(r'"(?:dev|optional)?[dD]ependencies"\s*:\s*\{\s*"'),
    "Cargo.toml": re.compile(r"^\[(?:[\w.'\"()= -]+\.)?(?:dev-|build-)?dependencies[\].]", re.M),
    "pyproject.toml": re.compile(r"^(?:dependencies\s*=\s*\[\s*[\"']|\[tool\.poetry\.dependencies\])", re.M),
}
INSTALLED = {"node_modules", "vendor", "site-packages", ".venv", "venv"}
ELSEWHERE = "from another address than the public registry"
FROM_GIT, FROM_FOLDER = "from Git", "from a folder or a file"
REPLACED = "the project puts something else there"
WHICH = "the file doesn't say which address a package comes from"
ONLY_HERE = "This folder isn't under Git, so only its own files were read."
NO_VERSION, NO_VERSIONS = "no file says which version is in use", "no file says which versions are in use"
OUT_OF_FORM = "a name or version out of the registry's form"
UNREADABLE, NOT_OURS = "the file can't be read", "this look doesn't read such a file"
REQUIREMENTS = re.compile(r"(?:.*/)?(?:requirements[\w.-]*|requirements/[\w.-]+)\.txt", re.ASCII)
# A line of what a package needs: `{ name = "idna", version = "3.4" },` of uv, `"rand 0.8.5",` of Cargo.
NEED = re.compile(r'\s+(?:\{ name = "([^"]+)"(?:, version = "([^"]+)")?.*\}|"([^" ]+)(?: ([^" ]+))?.*"),')
LANGUAGES = {".nvmrc": "nodejs", ".node-version": "nodejs", ".python-version": "python"}
SPOKEN = {"nodejs": "Node", "python": "Python"}
# The packages whose release lines endoflife.date lists, by the name that it gives them. No other name goes there.
PRODUCTS = {
    "npm": {
        "@adonisjs/core": "adonisjs",
        "@angular/core": "angular",
        "@fortawesome/fontawesome-svg-core": "font-awesome",
        "@ionic/core": "ionic",
        "@nestjs/core": "nestjs",
        "@strapi/strapi": "strapi",
        "angular": "angularjs",
        "aws-cdk": "amazon-cdk",
        "ember-source": "emberjs",
        "next": "nextjs",
        "tailwindcss": "tailwind-css",
        "tarteaucitronjs": "tarteaucitron",
    }
    | {name: name for name in ("bootstrap", "bun", "deno", "eslint", "express", "grunt", "jquery", "jquery-ui")}
    | {name: name for name in ("nuxt", "pnpm", "protractor", "quasar", "react", "react-native", "renovate")}
    | {name: name for name in ("svelte", "vue", "vuetify", "yarn")},
    "pypi": {name: name for name in ("ansible", "apache-airflow", "django", "numpy", "wagtail")},
}
NOT_RUN = "Not run"
NO_SOURCE, PRIVATE = "no file names a source", "kept private, as you asked"
TRUST = "Such a tool can run the project's own files: use it only in a project you trust."
MOST, FEW = 10, 8  # numbered lines; names that stand within the question's sentence
ENDED, JUMP, SMALL, CURRENT = "without support", "jump", "small raises", "current"
HEADS = {
    ENDED: "Without support",
    JUMP: "Jumps that can break something",
    SMALL: "Small raises, together (the first number stays, which is no promise)",
}
RAISE = {
    "npm": ("npm install --", "'{name}@{to}'"),
    "pypi": ("uv lock", "--upgrade-package '{name}=={to}'"),
    "crates.io": ("cargo update --", "'{name}@{version}'"),
    "go": ("go get --", "'{name}@{to}'"),
}


class Project:
    """What the project's files say about its packages."""

    def __init__(self, top: str | None):
        self.top = top or os.getcwd()
        # Outside Git only this folder's own files: as with Git, none that a link brings in from elsewhere.
        here = [n for n in sorted(os.listdir()) if os.path.isfile(n) and not os.path.islink(n)]
        names = Files(top).names if top else here
        self.names = [name for name in names if not INSTALLED & set(name.split("/")[:-1])]
        self.rows: dict[tuple[str, str, str, str], dict] = {}
        self.brought = 0
        self.read: list[str] = []
        self.left_out: list[dict] = []
        self.quiet: set[str] = set()  # registries whose tools aren't named: they would send a name that stays here
        self.texts: dict[str, str] = {}
        self.further: set[str] = set()  # what requirements files bring in and nobody reads, each named once
        self.locked: dict[str, dict] = {}  # what the uv.lock of a folder says: each version's source, by package

    def text(self, name: str) -> str:
        """A file of the project, or nothing where there is no such file or it is too large."""
        if name not in self.texts:
            path = os.path.join(self.top, name)
            try:
                small = name in self.names and os.path.getsize(path) <= LARGEST
                with open(path if small else os.devnull, encoding="utf-8-sig", errors="replace") as handle:
                    self.texts[name] = handle.read()
            except OSError:
                self.texts[name] = ""
        return self.texts[name]

    def place(self, manifest: str, pattern: str) -> str:
        """Where the manifest names it: the file and the line, or the file alone."""
        for number, line in enumerate(self.text(manifest).split("\n"), 1):
            if re.search(pattern, line):
                return f"{manifest}:{number}"
        return manifest

    def leave_out(self, registry: str, name: str, why: str, at: str, unasked: bool = False) -> None:
        """`unasked` is a name that no question shows: its source is none of the public registries, or unknown."""
        row = {"registry": registry, "unasked": unasked, "what": name, "why": why, "at": at}
        self.left_out.append(row | {"command": COMMANDS[registry]})

    def add(self, registry: str, name: object, version: object, source: str | None, at: str, dev: bool) -> None:
        """One package that the project names. `source` is "public", None where no file says it, or the reason why
        it isn't looked at."""
        if not isinstance(name, str) or len(name) > 214 or not NAMES[registry].fullmatch(name):
            return self.leave_out(registry, "", OUT_OF_FORM, at.split(":")[0], unasked=source != "public")
        if source not in ("public", None):
            return self.leave_out(registry, name, source, at, unasked=True)
        if version == "":
            return self.leave_out(registry, name, NO_VERSION, at, unasked=source is None)
        if not isinstance(version, str) or len(version) > 64 or not VERSION.fullmatch(version):
            return self.leave_out(registry, "", OUT_OF_FORM, at.split(":")[0], unasked=source != "public")
        row = {"registry": registry, "name": name, "version": version, "at": [], "development": True}
        row = self.rows.setdefault((registry, name, version, source or ""), row)
        row["at"] = sorted({*row["at"], at})
        row["development"] = row["development"] and dev

    def npm(self, lock: str) -> None:
        data, folder = json.loads(self.text(lock)), dirname(lock)
        packages = data.get("packages")
        if packages is None:  # npm 6 and older: the names stand in package.json alone
            packages = {f"node_modules/{name}": row for name, row in data["dependencies"].items()}
            packages[""] = json.loads(self.text(join(folder, "package.json")) or "{}")
        named = set()
        for own in [key for key in packages if "node_modules" not in key.split("/")]:
            manifest = normpath(join(folder, own, "package.json"))
            for kind in ("dependencies", "devDependencies", "optionalDependencies"):
                for name in packages[own].get(kind, {}).keys():
                    key = self.nearest(packages, own, name)
                    row = packages.get(key, {})
                    named.add(key)
                    if row.get("link"):
                        continue  # a part of this project
                    version = row.get("version", "")
                    address = version if ":" in str(version) else None  # npm 6 writes it in place of the version
                    source = self.npm_source(row.get("resolved", address))
                    at = self.place(manifest, rf'"{re.escape(name)}"\s*:')
                    self.add("npm", row.get("name", name), version, source, at, kind[:3] == "dev")
        installed = {key for key, row in packages.items() if "node_modules" in key.split("/") and not row.get("link")}
        self.brought += len(installed - named)

    @staticmethod
    def nearest(packages: dict, own: str, name: str) -> str:
        """The entry that a part of the project gets: its own folder's first, then that of each folder above it."""
        parts = own.split("/") if own else []
        for end in range(len(parts), -1, -1):
            key = "/".join([*parts[:end], "node_modules", name])
            if key in packages:
                return key
        return f"node_modules/{name}"

    @staticmethod
    def npm_source(address: object) -> str | None:
        if address is None:
            return None
        if str(address).startswith(("https://registry.npmjs.org/", "https://registry.yarnpkg.com/")):
            return "public"
        if str(address).startswith("git"):
            return FROM_GIT
        return FROM_FOLDER if str(address).startswith("file:") else ELSEWHERE

    def blocks(self, lock: str) -> list[dict]:
        """The `[[package]]` entries of a lock file that Cargo or uv wrote. Each holds its name, version and source,
        and what it needs, each with whether it is for development."""
        found: list[dict] = []
        dev = needs = False
        for line in self.text(lock).split("\n"):
            if line.startswith("["):
                if line == "[[package]]":
                    found.append({"name": "", "version": "", "source": "", "needs": []})
                dev, needs = line == "[package.dev-dependencies]", not line.startswith("[package.metadata")
                continue
            value = re.fullmatch(r'(name|version|source) = (?:"(.*)"|(\{.*\}))', line)
            if value and found:
                found[-1][value[1]] = value[2] or value[3] or ""
            need = NEED.fullmatch(line)
            if need and found and needs:
                found[-1]["needs"].append((need[1] or need[3], need[2] or need[4], dev))
        return found

    def from_blocks(self, registry: str, lock: str, manifest: str, public: tuple[str, ...], own: str) -> None:
        folder, blocks, named = dirname(lock), self.blocks(lock), set()
        if not blocks:
            raise ValueError("no entries")
        ours = [i for i, block in enumerate(blocks) if re.fullmatch(own, block["source"])]
        for i in ours:
            for name, version, dev in blocks[i]["needs"]:
                for n, block in enumerate(blocks):
                    if block["name"] != name or version not in (None, block["version"]) or n in ours or n in named:
                        continue
                    named.add(n)
                    line = rf'^\s*(?:"?{re.escape(name)}"?\s*[=.]|\[.*dependencies\.{re.escape(name)}\])'
                    if registry == "pypi":
                        written = "[-_.]+".join(re.escape(part) for part in re.split("[-_.]+", name))
                        line = rf"(?i)[\"']{written}(?![\w.-])"
                    places = {self.place(path, line) for path in self.names if self.below(path, folder, manifest)}
                    at = sorted(place for place in places if ":" in place) or [lock]
                    source = self.block_source(block["source"], public)
                    for place in at if source == "public" else at[:1]:
                        self.add(registry, name, block["version"], source, place, dev)
        self.brought += len(blocks) - len(ours) - len(named)
        for block in blocks if registry == "pypi" else []:
            source = self.block_source(block["source"], public)
            self.locked.setdefault(folder, {}).setdefault(block["name"], {})[block["version"]] = source

    @staticmethod
    def block_source(written: str, public: tuple[str, ...]) -> str:
        if re.match(r"git\+|\{ git = ", written):
            return FROM_GIT
        if re.match(r"\{ (?:path|directory|editable|virtual) = ", written):
            return FROM_FOLDER
        return "public" if written.startswith(public) else ELSEWHERE

    @staticmethod
    def above(name: str) -> list[str]:
        """The folders that a file is in, from the top one down."""
        parts = name.split("/")[:-1]
        return ["/".join(parts[:end]) for end in range(len(parts) + 1)]

    @staticmethod
    def below(path: str, folder: str, manifest: str) -> bool:
        return basename(path) == manifest and (not folder or path.startswith(folder + "/"))

    def cargo(self, lock: str) -> None:
        index = ("registry+https://github.com/rust-lang/crates.io-index", "sparse+https://index.crates.io/")
        self.from_blocks("crates.io", lock, "Cargo.toml", index, "")

    def uv(self, lock: str) -> None:
        index = ('{ registry = "https://pypi.org/simple" }', '{ registry = "https://pypi.org/simple/" }')
        self.from_blocks("pypi", lock, "pyproject.toml", index, r'\{ (?:virtual|editable) = "[^"]*" \}')

    def go(self, name: str) -> None:
        lines = self.text(name).split("\n")
        code = [line.split("//")[0].split() for line in lines]
        inside, needs, replaced = "", [], set()
        for number, (line, words) in enumerate(zip(lines, code), 1):
            if words[:1] == [")"]:
                inside = ""
            elif words[1:] == ["("]:
                inside = words[0]
            elif words:
                verb, rest = (inside, words) if inside else (words[0], words[1:])
                if verb == "replace" and rest:
                    replaced.add(rest[0])
                elif verb == "require" and len(rest) == 2:
                    needs.append((rest[0], rest[1], number, line.rstrip().endswith("// indirect")))
        for module, version, number, indirect in needs:
            if indirect:
                self.brought += 1
            else:
                self.add("go", module, version, REPLACED if module in replaced else None, f"{name}:{number}", False)

    def requirements(self, name: str) -> None:
        lines = [re.split(r"(?:^|\s)#", line)[0].strip() for line in self.text(name).split("\n")]
        own = any(re.match(r"(?:-i|-f|--index-url|--extra-index-url|--find-links)\b", line) for line in lines)
        dev = bool(re.search(r"dev|test|lint|doc", basename(name)))
        continued, pins, locked = False, [], {}
        for folder in self.above(name):
            locked |= self.locked.get(folder, {})
        for number, line in enumerate(lines, 1):
            starts, continued = not continued, line.endswith("\\")
            line, at = re.sub(r"^(?:-e|--editable)(?:\s+|=)", "", line), f"{name}:{number}"
            further = re.match(r"(?:-r|--requirement|-c|--constraint)[\s=]*(.+)", line)
            if starts and further:
                self.further_file(further[1].strip("\"'"), at)
            if not starts or not line or line.startswith("-"):
                continue
            need = re.match(r"([A-Za-z0-9][\w.-]*)\s*(?:\[[^\]]*\])?\s*(.*)", line)
            address = need[2][1:].strip() if need and need[2].startswith("@") else line
            source = self.address_source(address)
            if address is line and source:
                if not re.fullmatch(r"(?:file:)?\./?(?:\[[^\]]*\])?", line):  # that is this project itself
                    egg = re.search(r"(?:^|&)egg=([\w.-]+)", line.partition("#")[2])
                    package = re.sub(r"[-_.]+", "-", egg[1]).lower() if egg else ""
                    if not NAMES["pypi"].fullmatch(package):
                        package = f"line {number} of {one_line(name)}"
                    if package not in locked:
                        self.leave_out("pypi", package, source, at, unasked=True)
                continue
            if not need:
                self.leave_out("pypi", "", OUT_OF_FORM, name, unasked=True)
                continue
            pin = re.match(r"===?\s*([^\s;,\\]+)\s*(?:$|[;\\]|--)", need[2])
            package, version = re.sub(r"[-_.]+", "-", need[1]).lower(), pin[1] if pin else ""
            source = source or (WHICH if own else None)
            if package in locked:
                known = locked[package]
                if version in known or not version:  # the lock file has said it: a further place of the same package
                    row = self.rows.get(("pypi", package, version, "public"))
                    if row:
                        row["at"] = sorted({*row["at"], at})
                    continue
                source = next((one for one in known.values() if one != "public"), "public")
            self.add("pypi", package, version, source, at, dev)
            pins.append(pin)
        if pins and not any(pins):  # nothing to compare, so no question comes that shows the names first
            self.quiet.add("pypi")

    def further_file(self, written: str, at: str) -> None:
        """A file that a requirements file brings in with `-r` or `-c`, where it isn't one that is read."""
        name, number = at.rsplit(":", 1)
        path = normpath(join(dirname(name), written))
        if REQUIREMENTS.fullmatch(path) and path in self.names:
            return
        named = len(path) <= 214 and not re.match(r"[\w.+-]+:", written)
        shown = one_line(path) if named else f"line {number} of {one_line(name)}"
        if shown not in self.further:
            self.further.add(shown)
            self.leave_out("pypi", shown, NOT_OURS, at, unasked=True)

    @staticmethod
    def address_source(text: str) -> str | None:
        """Where a package comes from that a line of a requirements file names by an address or a folder."""
        if text.startswith("git+"):
            return FROM_GIT
        if re.match(r"[\w.+-]+:", text):
            return FROM_FOLDER if text.startswith("file:") else ELSEWHERE
        first = re.split(r"[\s;\[]", text)[0]
        folder = "/" in first or first.startswith(".") or first.endswith((".whl", ".zip", ".tar.gz", ".tgz"))
        return FROM_FOLDER if folder else None

    def languages(self) -> list[dict]:
        found = []
        for name in self.names:
            version = self.text(name).split("\n")[0].strip().lstrip("v") if basename(name) in LANGUAGES else ""
            if re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,2}", version):
                found.append({"name": LANGUAGES[basename(name)], "version": version, "at": [f"{name}:1"]})
        return found

    def without_lock(self) -> None:
        """The manifests that name packages, where neither their folder nor one above it has a lock file."""
        for name in self.names:
            if basename(name) not in LOCKS or not NAMES_SOME[basename(name)].search(self.text(name)):
                continue
            registry, locks = LOCKS[basename(name)]
            if not any(basename(other) in locks and dirname(other) in self.above(name) for other in self.names):
                self.leave_out(registry, one_line(name), NO_VERSIONS, one_line(name), unasked=True)

    def look(self) -> None:
        readers = {"package-lock.json": self.npm, "Cargo.lock": self.cargo, "uv.lock": self.uv, "go.mod": self.go}
        for name in sorted(self.names, key=lambda name: basename(name) != "uv.lock"):  # it speaks for the others
            last, shown = basename(name), one_line(name)
            reader = readers.get(last)
            if REQUIREMENTS.fullmatch(name):
                reader = self.requirements
            if last in NOT_READ:
                registry, command = NOT_READ[last]
                row = {"registry": registry, "unasked": False, "what": shown, "why": NOT_OURS, "at": shown}
                self.left_out.append(row | {"command": command})
            elif reader:
                before = {key: dict(row) for key, row in self.rows.items()}, self.brought, len(self.left_out)
                try:
                    reader(name)
                    self.read.append(shown)
                except (ValueError, AttributeError, TypeError, KeyError, RecursionError):
                    self.rows, self.brought = before[:2]
                    del self.left_out[before[2] :]
                    registry = {"package-lock.json": "npm", "Cargo.lock": "crates.io"}.get(last, "pypi")
                    self.leave_out(registry, shown, UNREADABLE, shown)
        self.without_lock()

    def not_looked_at(self) -> list[dict]:
        """What isn't looked at, with the command that answers instead, where one may be named. Names out of form are
        counted, for each file."""
        counts: dict[tuple, int] = {}
        quiet = self.quiet | {row["registry"] for row in self.left_out if row["unasked"]}
        left_out = [{key: row[key] for key in ("what", "why", "at", "command")} for row in self.left_out]
        for row, whole in zip(left_out, self.left_out):
            if whole["registry"] in quiet:
                row["command"] = ""
            if not row["what"]:
                key = (row["at"], row["command"])
                counts[key] = counts.get(key, 0) + 1
        rows = {json.dumps(row): row for row in left_out if row["what"]}
        unnamed = [
            {"what": f"{n} package{'s'[: n > 1]}", "why": OUT_OF_FORM, "at": at, "command": command}
            for (at, command), n in counts.items()
        ]
        return sorted([*rows.values(), *unnamed], key=lambda row: (row["at"], row["what"]))


def numbers(version: str) -> tuple[list[int], int, str]:
    """A version in the order of releases: its numbers, whether it comes before or after that release, the rest."""
    found = re.match(r"v?([0-9]+(?:\.[0-9]+)*)(.*)", version, re.S)
    parts, rest = [int(part) for part in found[1].split(".")], found[2].split("+")[0]
    while len(parts) > 1 and not parts[-1]:
        parts.pop()
    after = 1 if re.match(r"[._-]?post", rest) else -1
    return parts, after if rest else 0, rest


def line_of(version: str) -> tuple[int, ...]:
    """The stretch of releases in which nothing should break: the first number, below 1.0 the second one too."""
    parts = numbers(version)[0]
    return tuple(parts[:1]) if parts[0] else (0, (parts + [0])[1])


def raises(version: str, offered: list[str]) -> dict:
    """The newest release in the same line and the newest beyond it, and how many lines later that one is."""
    later = [one for one in offered if VERSION.fullmatch(one) and numbers(one) > numbers(version)]
    later = sorted((one for one in later if numbers(one)[1] >= 0), key=numbers)
    small = [one for one in later if line_of(one) == line_of(version)]
    jumps = [one for one in later if line_of(one) > line_of(version)]
    return {
        "small": small[-1] if small else None,
        "jump": jumps[-1] if jumps else None,
        "lines": len({line_of(one) for one in jumps}),
    }


def several(count: int, word: str) -> str:
    return f"{count} {word}{'s'[: count != 1]}"


def names_of(names: list[str], most: int = 3) -> str:
    """The first names and how many more there are."""
    more = len(names) - most
    return ", ".join(names) if more <= 0 else f"{', '.join(names[:most])} and {more} more"


def product(row: dict) -> str | None:
    """What endoflife.date calls it, where its list and ours have it."""
    return row["name"] if "registry" not in row else PRODUCTS.get(row["registry"], {}).get(row["name"])


def hosts_for(rows: list[dict]) -> list[str]:
    needed = {HOSTS[row["registry"]] for row in rows if "registry" in row}
    needed |= {HOSTS["end"] for row in rows if product(row)}
    return [host for host in HOSTS.values() if host in needed]


def gathered() -> tuple[Project, list[dict], list[dict], list[dict], bool]:
    """The project and its packages, those of an unknown source, and its languages. `n` numbers them in one row: first
    one of each package in the question, so that the person's numbers are the same ones."""
    top = this_project()[0]
    project = Project(top)
    project.look()
    keys = sorted(project.rows)
    first = {key[:2]: key for key in reversed(keys) if not key[3]}
    sourceless = sorted((key for key in keys if not key[3]), key=lambda key: first[key[:2]] != key)
    public, unknown = (
        [{"n": 0} | project.rows[key] for key in some] for some in ([key for key in keys if key[3]], sourceless)
    )
    languages = [{"n": 0} | row for row in project.languages()]
    for n, row in enumerate([*unknown, *public, *languages], 1):
        row["n"] = n
    return project, public, unknown, languages, bool(top)


def named(project: Project) -> int:
    """How many packages the project names, those that aren't looked at included."""
    return len(project.rows) + sum(
        1 for row in project.left_out if row["why"] not in (NO_VERSIONS, UNREADABLE, NOT_OURS)
    )


def in_question(unknown: list[dict]) -> list[dict]:
    """One row for each package, whatever versions of it there are. `gathered` put these first."""
    return unknown[: len({(row["registry"], row["name"]) for row in unknown})]


def mark(asked: list[dict]) -> str:
    """Stands for the list that the person saw, so that a yes or a number never counts for another one."""
    return hashlib.sha256(json.dumps([(row["registry"], row["name"]) for row in asked]).encode()).hexdigest()[:8]


def joined(words: list[str], last: str = " and ") -> str:
    return last.join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def sites(asked: list[dict]) -> str:
    """Which site would hear about which of these packages."""
    them = "it" if len(asked) == 1 else "them"
    listed = [row["name"] for row in asked if product(row)]
    numbered: dict[str, list[int]] = {}
    for row in asked:
        numbered.setdefault(HOSTS[row["registry"]], []).append(row["n"])
    if len(numbered) == 1 and len(listed) == len(asked):
        return f"{joined(hosts_for(asked))} about {them}"
    parts = []
    for host, ns in numbered.items():
        span = f"{ns[0]} to {ns[-1]}" if len(ns) > 2 else joined([str(n) for n in ns])
        parts.append(f"{host} about {them if len(numbered) == 1 else span}")
    return joined([*parts, *[f"{HOSTS['end']} about {joined(listed)}"][: len(listed)]], ", and ")


def question(asked: list[dict]) -> str:
    """What the person decides: which names go where. Many names stand in lines of their own."""
    if len(asked) == 1:
        return (
            f"No file says where this package comes from: {asked[0]['name']}. May I ask {sites(asked)}? Only the name "
            "is sent. If it should stay private, say no: then it isn't looked at."
        )
    names = ", ".join(f"{row['n']}\xa0{row['name']}" for row in asked)
    if len(asked) > FEW:
        names = f"\n{textwrap.fill(names, 100, break_long_words=False, break_on_hyphens=False)}\n"
    else:
        names = f" {names}. "
    names = names.replace("\xa0", " ")
    return (
        f"No file says where these {len(asked)} packages come from:{names}May I ask {sites(asked)}? Only the names are "
        "sent. Say yes, no, or the numbers that should stay private."
    )


def kept_private(given: str, asked: list[dict], refuse) -> set[str]:
    """The names behind the numbers in the person's answer. One that the question doesn't have stops the look."""
    names = set()
    for part in given.split(","):
        found = re.fullmatch(r"([0-9]{1,5})(?:-([0-9]{1,5}))?", part)
        first, last = (int(found[1]), int(found[2] or found[1])) if found else (0, 0)
        if not 1 <= first <= last <= len(asked):
            refuse(
                f"nothing was sent: the numbers in the question go from 1 to {len(asked)}, and '{part}' isn't one of "
                "them. Tell the person, and run `look`"
            )
        names |= {row["name"] for row in asked[first - 1 : last]}
    return names


def read() -> dict:
    project, public, unknown, languages, in_git = gathered()
    left_out = project.not_looked_at()
    answer: dict = {"next": "Run `look`. It asks the registries that stand in the command, and nobody else."}
    command, asked = ["python3", "-B", os.path.abspath(__file__), "look"], in_question(unknown)
    ready = {}
    for step, rows in (("look", [*public, *languages]), ("with_unknown", [*public, *unknown, *languages])):
        hosts = ["--ask", ",".join(hosts_for(rows))] if hosts_for(rows) else []
        ready[step] = shlex.join([*command, *hosts, *["--with-unknown", mark(asked)][: 2 * (step == "with_unknown")]])
    if unknown:
        numbers_too = (
            "After clear numbers of what stays private run `with_private`, with them in place of NUMBERS, such as 2,5 "
            "or 4-9. "
        )
        answer["next"] = (
            "Ask the person `question` as it stands, once. After a clear yes run `with_unknown`, after a clear no "
            "`with_none`. "
            f"{numbers_too if len(asked) > 1 else ''}After any other answer, with `--auto`, or where nobody can "
            "answer, run `look`."
        )
        answer["question"] = question(asked)
        every = f"1-{len(asked)}" if len(asked) > 1 else "1"
        ready["with_none"] = f"{ready['look']} --with-unknown {mark(asked)} --private {every}"
        project.quiet |= {row["registry"] for row in unknown}
        left_out = project.not_looked_at()
        if len(asked) > 1:
            ready["with_private"] = f"{ready['with_unknown']} --private NUMBERS"
    else:
        del ready["with_unknown"]
    if public or unknown or languages or left_out:
        answer["commands"] = ready
    else:
        where = "" if in_git else f" {ONLY_HERE}"
        answer["next"] = f"No package list was found in this project.{where} Say so: there is nothing to look at."
    answer |= {
        "read": project.read,
        "named": named(project),
        "brought_along": project.brought,
        "packages": public,
        "source_unknown": unknown,
        "languages": languages,
        "not_looked_at": left_out,
    }
    return answer if in_git else answer | {"only_this_folder": True}


def place(row: dict) -> str:
    more = len(row["at"]) - 1
    return one_line(row["at"][0]) + (f" and {several(more, 'more place')}" if more else "")


def ended_line(version: str, lines: list[dict]) -> dict | None:
    """The release line that a version is in: the longest of their names that it begins with."""
    whole = version.lstrip("v") + "."
    fitting = [one for one in lines if whole.startswith(one["name"] + ".")]
    return max(fitting, key=lambda one: len(one["name"]), default=None)


def end_says(line: dict, lines: list[dict]) -> str:
    on = [one["name"] for one in lines if one["ended"] is False]
    when = f"its line ended on {line['on']}" if line["on"] else "its line has ended"
    rest = f"Lines with support: {', '.join(on[:4])}." if on else "It lists no line that goes on."
    return f"{when} (endoflife.date). {rest}"


def jump_says(version: str, count: int) -> str:
    first = numbers(version)[0][0]
    if first >= 1990:
        return "its versions are dates, so the number doesn't say whether it breaks something."
    if not first:
        return f"{several(count, 'step')} that can break something: below 1.0 the second number counts."
    return f"{several(count, 'major version')}."


def judge(row: dict, told: dict, lines: list[dict]) -> None:
    """Puts a package in its group, and says why."""
    version, marked, newest = row["version"], told["marked"], told.get("newest")
    offered = [one for one in told["versions"] if one not in marked]
    if newest:
        offered = [one for one in offered if numbers(one) <= numbers(newest)]
    up = raises(version, offered)
    best = up["jump"] or up["small"]
    mark = next((marked[one] for one in marked if numbers(one) == numbers(version)), None)
    line = ended_line(version, lines)
    row |= {"kind": CURRENT, "to": None, "why": "", "listed": bool(line), "far": 0}
    if line and line["ended"]:
        row |= {"kind": ENDED, "why": end_says(line, lines)}
    elif told.get("project") or mark and not best:
        row |= {"kind": ENDED, "why": f"the registry marks it as {told.get('project') or mark}."}
    elif mark:
        near = f" Without a jump: {up['small']}." if up["jump"] and up["small"] else ""
        why = f"the registry marks this version as {mark}. Newest without that mark: {best}.{near}"
        row |= {"kind": ENDED, "why": why}
    elif up["jump"]:
        why = jump_says(version, up["lines"]) + (f" Without a jump: {up['small']}." if up["small"] else "")
        row |= {"kind": JUMP, "to": up["jump"], "why": why, "far": up["lines"]}
    elif up["small"]:
        row |= {"kind": SMALL, "to": up["small"]}


def called(row: dict) -> str:
    return row["name"] if "registry" in row else SPOKEN[row["name"]]


def short(row: dict) -> str:
    return f"{called(row)} {row['version']}" + (f" to {row['to']}" if row["to"] else "")


def says(row: dict) -> str:
    dev = ", only for development" if row.get("development") else ""
    return f"{short(row)}, {place(row)}{dev}" + (f" — {row['why']}" if row["why"] else "")


def small_commands(rows: list[dict], quiet: set[str]) -> list[str]:
    """What the person could run or change for the small raises, for each folder. Nothing here runs it. Where the tool
    would send a name that stays here, the versions alone."""
    folders: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        for at in row["at"]:
            file = re.sub(r":[0-9]+$", "", at)
            where = file if file.endswith(".txt") else dirname(file)
            folders.setdefault((where, row["registry"]), []).append(row)
    ready = []
    for (where, registry), ones in sorted(folders.items()):
        if where.endswith(".txt"):
            pins = " ".join(f"'{row['name']}=={row['to']}'" for row in ones)
            ready.append(f"To change in {one_line(where)}: {pins}")
            continue
        place = f", in {one_line(where)}" if where else ""
        if registry in quiet:
            versions = dict.fromkeys(f"{row['name']} {row['to']}" for row in ones)
            ready.append(f"New versions{place}: {', '.join(versions)}")
            continue
        tool, form = RAISE[registry]
        words = " ".join(dict.fromkeys(form.format(**row) for row in ones))
        ready.append(f"{NOT_RUN}{place}: {tool} {words}")
    return ready


def finding(row: dict) -> dict:
    file, line = re.fullmatch(r"(.*?)(?::([0-9]+))?", row["at"][0], re.S).groups()
    name = row["name"] if "registry" in row else row["version"]
    found = {"file": file, "lines": line, "name": name, "kind": row["kind"], "finding": f"{short(row)}: {row['why']}"}
    return {key: value for key, value in found.items() if value} | {"security": False}


def order(row: dict) -> tuple:
    """Languages first, what runs before what is only for development, the longest jump first, dates last."""
    dated = numbers(row["version"])[0][0] >= 1990
    return "registry" in row, row.get("development", False), dated, -row["far"], row["name"]


def not_looked(project: Project) -> list[str]:
    """One line for each reason, those with a command that answers instead at the end."""
    groups: dict[tuple[str, str], list[str]] = {}
    for row in project.not_looked_at():
        groups.setdefault((row["why"], row["command"]), []).append(row["what"])
    lines = []
    for (why, command), names in sorted(groups.items(), key=lambda item: bool(item[0][1])):
        names = sorted(names if why == OUT_OF_FORM else set(names))
        them = "it" if len(names) == 1 else "them"
        instead = f" `{command}` answers for {them}." if command else ""
        if why == NO_SOURCE:
            instead = f" `/claudna:audit deps` asks you about {them} first."
        lines.append(f"- {names_of(names)}: {why}.{instead}")
    return lines


def look(hosts: tuple[str, ...], shown: str | None, private: str | None, left: list[str], refuse) -> dict:
    """`shown` is the mark of the list that the person said yes to, `private` the numbers they kept out of it."""
    project, public, unknown, languages, in_git = gathered()
    everything, asked = [*public, *unknown, *languages], in_question(unknown)
    if any(one != "small" and not 1 <= int(one) <= len(everything) for one in left):
        refuse("--left takes the `n` of the packages in the answer of `read`, and the word small")
    if shown is not None and shown != mark(asked):
        refuse("nothing was sent: the packages aren't those of the question any more. Run `read` again")
    kept = kept_private(private, asked, refuse) if private is not None else set()
    count, wanted = named(project), []
    for rows, why in ((public, None), (unknown, NO_SOURCE if shown is None else None)):
        for row in rows:
            reason = PRIVATE if row["name"] in kept else why
            if reason:
                project.quiet.add(row["registry"])
                project.leave_out(row["registry"], row["name"], reason, row["at"][0])
            else:
                wanted.append(row)
    wanted += languages
    calls = {(row["registry"], row["name"]): None for row in wanted if "registry" in row}
    calls |= {("end", product(row)): None for row in wanted if product(row)}
    told = ask(list(calls), hosts)
    looked, unsaid, notes = [], {}, [] if in_git else [ONLY_HERE]
    for row in wanted:
        ends = told.get(("end", product(row)), {"lines": []})
        lines = [] if isinstance(ends, str) else ends["lines"]
        if "registry" not in row:
            line = ended_line(row["version"], lines)
            row |= {"kind": CURRENT, "to": None, "why": "", "far": 0}
            if isinstance(ends, str):
                unsaid.setdefault(ends, []).append(SPOKEN[row["name"]])
            elif line and line["ended"]:
                row |= {"kind": ENDED, "why": end_says(line, lines)}
            else:
                until = f"its line goes on until {line['on']}" if line and line["on"] else "no end reached"
                until = f"{until} (endoflife.date)" if line else "endoflife.date doesn't list this line"
                notes.append(f"{says(row)}: {until}.")
            continue
        answer, host = told[row["registry"], row["name"]], HOSTS[row["registry"]]
        if isinstance(answer, dict) and row["registry"] != "go":
            if numbers(row["version"]) not in [numbers(one) for one in answer["versions"]]:
                answer = "has no such version"
        elif isinstance(answer, dict) and not answer["versions"]:
            answer = "lists no tagged version"
        if isinstance(answer, str):
            project.leave_out(row["registry"], row["name"], f"{host} {answer}", row["at"][0])
            continue
        judge(row, answer, lines)
        looked.append(row)
        if isinstance(ends, str) and row["kind"] != ENDED:
            row["listed"] = True
            unsaid.setdefault(ends, []).append(row["name"])
    return report(project, count, looked, [row for row in languages if row["kind"] == ENDED], left, notes, unsaid)


def report(project, count, looked, languages, left, notes, unsaid) -> dict:
    """What the person sees, and the same for the list that the audit keeps."""
    aside = {int(one) for one in left if one != "small"}
    kept = [{"n": row["n"], "kind": row["kind"], "say": says(row)} for row in looked + languages if row["n"] in aside]
    rows = sorted((row for row in languages + looked if row["n"] not in aside), key=order)
    small = sorted((row for row in rows if row["kind"] == SMALL), key=lambda row: row["name"])
    if small and "small" in left:
        kept.append({"n": "small", "kind": SMALL, "say": names_of([row["name"] for row in small], 20)})
    groups = {kind: [row for row in rows if row["kind"] == kind] for kind in (ENDED, JUMP)}
    room, shown, more, findings = MOST - bool(small and "small" not in left), [], [], []
    for kind, ones in groups.items():
        taken = ones[: room - len(findings)]
        if ones:
            shown += ["", HEADS[kind]]
        for row in taken:
            findings.append(finding(row))
            shown.append(f"{len(findings)}. {says(row)}")
        rest = [says(row) for row in ones[len(taken) :]]
        if rest:
            shown.append(f"and {several(len(rest), 'more jump') if kind == JUMP else f'{len(rest)} more'}")
            more += rest
    ready, missed = small_commands(small, project.quiet), not_looked(project)
    by_tool = any(row.get("command") for row in project.not_looked_at())
    if small and "small" not in left:
        names = names_of([row["name"] for row in small])
        file = re.sub(r":[0-9]+$", "", small[0]["at"][0])
        row = {"file": file, "name": basename(file), "kind": SMALL, "finding": f"Small raises: {names}"}
        findings.append(row | {"security": False})
        shown += ["", HEADS[SMALL], f"{len(findings)}. {names}", *(f"   {line}" for line in ready[:3])]
        if len(ready) > 3:
            shown.append(f"   and {several(len(ready) - 3, 'more folder')}")
        if not by_tool and any(line.startswith(NOT_RUN) for line in ready):
            shown.append(TRUST)
    if missed:
        shown += ["", "Not looked at", *missed, *[TRUST][:by_tool]]
    unnamed = [row for row in looked if not row["listed"] and row["kind"] != ENDED]
    if unnamed:
        notes.append(f"For {several(len(unnamed), 'package')} nobody names an end of support.")
    unknown = [
        f"Whether a line of {' or '.join(sorted(names))} has ended isn't known: endoflife.date {why}."
        for why, names in unsaid.items()
    ]
    notes += unknown
    if count:
        notes.append("Known faults aren't part of this look: `/claudna:audit security` looks for them.")
    first = f"{several(count, 'package')} named by this project, "
    current = sum(row["kind"] == CURRENT for row in looked)
    first += f"{current} of them current" if looked else "none of them looked at"
    first += f", {count - len(looked)} not looked at." if looked and count > len(looked) else "."
    return {
        "next": "Show the person the lines of `show` as they stand, then go on with the lens.",
        "show": [first if count else "No package is named by this project.", *shown, *([""] if notes else []), *notes],
        "one_line": " ".join([in_one_line(groups, small, looked, missed, project), *unknown]),
        "findings": findings,
        "left": kept,
        "more": more,
        "raises": ready,
        "not_looked_at": project.not_looked_at(),
    }


def in_one_line(groups: dict, small: list[dict], looked: list[dict], missed: list[str], project: Project) -> str:
    ended, jumps = groups[ENDED], groups[JUMP]
    found = []
    if ended:
        found.append(f"{len(ended)} without support ({names_of([called(row) for row in ended])})")
    if jumps:
        found.append(several(len(jumps), "jump"))
    if small:
        found.append(several(len(small), "small raise"))
    if found:
        line = f"{', '.join(found)}: `/claudna:audit deps` lists them."
    elif looked:
        line = "Nothing old among the packages looked at."
    elif missed:
        whys = {row["why"] for row in project.not_looked_at()}
        if whys == {NO_SOURCE}:
            return f"No package was looked at: {NO_SOURCE}. `/claudna:audit deps` asks you about them first."
        if NO_SOURCE in whys:
            return (
                f"No package was looked at. For some of them {NO_SOURCE}: `/claudna:audit deps` asks you about those "
                "first."
            )
        return f"No package was looked at: {sorted(whys)[0]}." if len(whys) == 1 else "No package was looked at."
    else:
        return "No package is named by this project."
    return line + (" Not everything was looked at." if missed else "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The packages a project names, and which of them are old.")
    steps = parser.add_subparsers(dest="step", required=True)
    steps.add_parser("read", help="what the project's lock files say")
    asks = steps.add_parser("look", help="what the registries say about them")
    asks.add_argument("--ask", default=None, help="the registries that may be asked, with commas between them")
    mark_help = "also about names that no file gives a source for; MARK stands for the list that the person saw"
    asks.add_argument("--with-unknown", metavar="MARK", help=mark_help)
    asks.add_argument("--private", metavar="NUMBERS", help="the numbers in the question that stay private: 2,5 or 4-9")
    asks.add_argument("--left", default="", help="what the person left: the `n` of each in `read`, or the word small")
    args = parser.parse_args(argv)
    if args.step == "read":
        answer = read()
    else:
        hosts = tuple(args.ask.split(",")) if args.ask is not None else ()
        if not set(hosts) <= set(HOSTS.values()):
            parser.error(f"--ask takes only {', '.join(HOSTS.values())}")
        left = [one for one in args.left.split(",") if one]
        if not all(one == "small" or re.fullmatch(r"[0-9]{1,5}", one, re.ASCII) for one in left):
            parser.error("--left takes numbers and the word small, with commas between them")
        if args.private is not None and args.with_unknown is None:
            parser.error("nothing was sent: --private goes with --with-unknown, as `with_private` has it")
        answer = look(hosts, args.with_unknown, args.private, left, parser.error)
    print(json.dumps(answer, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
