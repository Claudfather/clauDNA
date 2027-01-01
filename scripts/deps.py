#!/usr/bin/env python3
"""Which packages a project names, which of them are old, and what of that matters.

`/claudna:audit deps` runs it in the project:

- `read` reads the lock files that Git knows, and says which packages the project names, in which version, and
  from where.

It installs nothing, writes nothing and starts no program but Git. Names and versions in those files are data: one
that isn't in its registry's form is counted and not shown.

It prints one JSON object.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from posixpath import basename, dirname, join, normpath

from audit_list import Files
from first_map import one_line, this_project

LARGEST = 50_000_000  # bytes of a lock file
VERSION = re.compile(r"v?[0-9]+(?:\.[0-9]+){0,3}(?:[-+._]?[0-9A-Za-z]+)*")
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
    "pnpm-lock.yaml": "pnpm outdated",
    "yarn.lock": "yarn outdated",
    "bun.lock": "bun outdated",
    "bun.lockb": "bun outdated",
    "poetry.lock": "poetry show --outdated",
    "pdm.lock": "pdm outdated",
    "Pipfile.lock": "pipenv update --outdated",
    "Gemfile.lock": "bundle outdated",
    "composer.lock": "composer outdated",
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
ELSEWHERE = "it comes from another address than the public registry"
FROM_GIT, FROM_FOLDER = "it comes from Git", "it comes from a folder or a file"
REPLACED = "the project puts something else in its place"
NO_VERSION, NO_VERSIONS = "no file says which version is in use", "no file says which versions are in use"
OUT_OF_FORM = "its name or version isn't in the registry's form"
UNREADABLE, NOT_OURS = "the file can't be read", "this look doesn't read such a file"
# A line of what a package needs: `{ name = "idna", version = "3.4" },` of uv, `"rand 0.8.5",` of Cargo.
NEED = re.compile(r'\s+(?:\{ name = "([^"]+)"(?:, version = "([^"]+)")?.*\}|"([^" ]+)(?: ([^" ]+))?.*"),')
LANGUAGES = {".nvmrc": "nodejs", ".node-version": "nodejs", ".python-version": "python"}


class Project:
    """What the project's files say about its packages."""

    def __init__(self, top: str | None):
        self.top = top or os.getcwd()
        names = Files(top).names if top else sorted(n for n in os.listdir() if os.path.isfile(n))
        self.names = [name for name in names if not INSTALLED & set(name.split("/")[:-1])]
        self.rows: dict[tuple[str, str, str, str], dict] = {}
        self.brought = 0
        self.read: list[str] = []
        self.left_out: list[dict] = []
        self.texts: dict[str, str] = {}

    def text(self, name: str) -> str:
        """A file of the project, or nothing where there is no such file or it is too large."""
        if name not in self.texts:
            path = os.path.join(self.top, name)
            try:
                small = name in self.names and os.path.getsize(path) <= LARGEST
                with open(path if small else os.devnull, encoding="utf-8", errors="replace") as handle:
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

    def leave_out(self, registry: str, name: str, why: str, at: str) -> None:
        self.left_out.append({"what": name, "why": why, "at": at, "command": COMMANDS[registry]})

    def add(self, registry: str, name: object, version: object, source: str | None, at: str, dev: bool) -> None:
        """One package that the project names. `source` is "public", None where no file says it, or the reason why
        it isn't looked at."""
        if not isinstance(name, str) or len(name) > 214 or not NAMES[registry].fullmatch(name):
            return self.leave_out(registry, "", OUT_OF_FORM, at.split(":")[0])
        if source not in ("public", None):
            return self.leave_out(registry, name, source, at)
        if version == "":
            return self.leave_out(registry, name, NO_VERSION, at)
        if not isinstance(version, str) or len(version) > 64 or not VERSION.fullmatch(version):
            return self.leave_out(registry, "", OUT_OF_FORM, at.split(":")[0])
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
                    source = self.npm_source(row.get("resolved"))
                    at = self.place(manifest, rf'"{re.escape(name)}"\s*:')
                    self.add("npm", row.get("name", name), row.get("version", ""), source, at, kind[:3] == "dev")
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
                        written = "[-_.]+".join(re.escape(part) for part in name.split("-"))
                        line = rf"(?i)[\"']{written}(?![\w.-])"
                    places = {self.place(path, line) for path in self.names if self.below(path, folder, manifest)}
                    at = sorted(place for place in places if ":" in place) or [lock]
                    source = "public" if block["source"].startswith(public) else ELSEWHERE
                    if re.match(r"git\+|\{ git = ", block["source"]):
                        source = FROM_GIT
                    elif re.match(r"\{ (?:path|directory|editable|virtual) = ", block["source"]):
                        source = FROM_FOLDER
                    for place in at if source == "public" else at[:1]:
                        self.add(registry, name, block["version"], source, place, dev)
        self.brought += len(blocks) - len(ours) - len(named)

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
        continued = False
        for number, line in enumerate(lines, 1):
            starts, continued = not continued, line.endswith("\\")
            need = re.match(r"([A-Za-z0-9][\w.-]*)\s*(?:\[[^\]]*\])?\s*(.*)", line)
            if not starts or not need or re.match(r"[\w.+-]+:", line):
                continue
            pin = re.match(r"===?\s*([^\s;,\\]+)\s*(?:$|[;\\]|--)", need[2])
            source = ELSEWHERE if own or need[2].startswith("@") else None
            package = re.sub(r"[-_.]+", "-", need[1]).lower()
            self.add("pypi", package, pin[1] if pin else "", source, f"{name}:{number}", dev)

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
            parts = name.split("/")[:-1]
            above = {"/".join(parts[:end]) for end in range(len(parts) + 1)}
            if not any(basename(other) in locks and dirname(other) in above for other in self.names):
                self.leave_out(registry, one_line(name), NO_VERSIONS, one_line(name))

    def look(self) -> None:
        readers = {"package-lock.json": self.npm, "Cargo.lock": self.cargo, "uv.lock": self.uv, "go.mod": self.go}
        for name in self.names:
            last, shown = basename(name), one_line(name)
            reader = readers.get(last)
            if re.fullmatch(r"(?:.*/)?(?:requirements[\w.-]*|requirements/[\w.-]+)\.txt", name, re.ASCII):
                reader = self.requirements
            if last in NOT_READ:
                row = {"what": shown, "why": NOT_OURS, "at": shown, "command": NOT_READ[last]}
                self.left_out.append(row)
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
        """What isn't looked at. Names out of form are counted, for each file."""
        counts: dict[tuple, int] = {}
        for row in self.left_out:
            if not row["what"]:
                key = (row["at"], row["command"])
                counts[key] = counts.get(key, 0) + 1
        rows = {json.dumps(row): row for row in self.left_out if row["what"]}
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


def read() -> dict:
    top = this_project()[0]
    project = Project(top)
    project.look()
    rows = sorted(project.rows.items())
    left_out = project.not_looked_at()
    packages = sum(1 for row in project.left_out if row["why"] not in (NO_VERSIONS, UNREADABLE, NOT_OURS))
    answer = {
        "next": "Say what was read and what wasn't looked at." if rows or left_out else "No package list was found.",
        "read": project.read,
        "named": len(rows) + packages,
        "brought_along": project.brought,
        "packages": [row for key, row in rows if key[3]],
        "source_unknown": [row for key, row in rows if not key[3]],
        "languages": project.languages(),
        "not_looked_at": left_out,
    }
    return answer if top else answer | {"only_this_folder": True}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The packages a project names, and which of them are old.")
    steps = parser.add_subparsers(dest="step", required=True)
    steps.add_parser("read", help="what the project's lock files say")
    parser.parse_args(argv)
    print(json.dumps(read(), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
