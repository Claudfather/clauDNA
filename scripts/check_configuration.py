"""Check the installer reference against the controls declared in the package."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from resolve_memory_dir import SETTING_KEY as MEMORY_DIRECTORY
from skill_discovery import skill_dirs, walk_gate_files
from skill_frontmatter import parse_frontmatter

ENTRY_POINTS = ("README.md", "CLAUDE.md", "AGENTS.md", "SETUP_GUIDE.md")
SOURCES = ("lib", "plugin-hooks", "scripts", "skills", "agents", "shell", "project-template",
           ".claude-plugin", ".codex-plugin", ".cursor-plugin", ".agents")
# These build isolated environments or validate source. Their fixture assignments
# and Python identifiers cannot establish that the installed plugin reads a switch.
MAINTAINER_ONLY = {
    "scripts/qualify_package.py", "scripts/release_candidate.py", "scripts/release.sh",
    "scripts/routing_eval.py", "scripts/routing_eval_codex.py", "scripts/skill_checks.py",
    "scripts/validate-promotion-package.py",
}
# Only exact non-settings belong here. The launcher owns the child marker.
INTERNAL = {
    "CLAUDNA_SESSION_CHILD",
    "CLAUDNA_DELEGATE_JSON", "CLAUDNA_DELEGATE_EVIDENCE",  # heredoc delimiters
}
NAME = re.compile(r"\bCLAUDNA_[A-Z0-9_]+\b")
FLAG = re.compile(r"--[A-Za-z][\w-]*")


def prose(text: str) -> str:
    """Ignore commented text and examples inside Markdown fences."""
    return re.sub(r"<!--.*?-->|^ *(`{3,}|~{3,}).*?(?:^ *\1 *$|\Z)", "", text, flags=re.M | re.S)


def inventory(text: str) -> tuple[set[str], dict[str, set[str]]]:
    """Only complete three-column rows count. Prose, examples and cross-references do not."""
    settings = set()
    flags = {}
    for line in prose(text).splitlines():
        if not line.startswith("|") or not line.endswith("|"):
            continue
        cells = [cell.strip() for cell in line[1:-1].split("|")]
        if len(cells) != 3 or not all(cells):
            continue
        key, options, _ = cells
        settings.update(re.findall(r"`([\w.]+)`", key))
        for skill in re.findall(r"\]\(skills/([\w-]+)/SKILL\.md\)", key):
            flags.setdefault(skill, set()).update(re.findall(r"`(--[\w-]+)`", options))
    return settings, flags


def settings_keys(obj: dict, prefix: str = ""):
    """Map settings to dotted keys, stopping at operator-selected plugin and marketplace names."""
    for name, value in obj.items():
        key = prefix + name
        if isinstance(value, dict) and key not in {"enabledPlugins", "extraKnownMarketplaces"}:
            yield from settings_keys(value, key + ".")
        else:
            yield key


def check(root: Path) -> list[str]:
    reference = root / "CONFIGURATION.md"
    if not reference.is_file():
        return ["Missing CONFIGURATION.md"]
    documented, flags = inventory(reference.read_text())
    errors = []
    required = {MEMORY_DIRECTORY: root / "scripts/resolve_memory_dir.py"}
    for directory in SOURCES:
        for path in walk_gate_files(root / directory):
            if path.relative_to(root).as_posix() in MAINTAINER_ONLY:
                continue
            for name in NAME.findall(path.read_text()):
                if name not in INTERNAL:
                    required.setdefault(name, path)

    # An old example in an installer guide cannot keep a removed package switch alive.
    for key in sorted(documented - required.keys()):
        if NAME.fullmatch(key):
            errors.append(f"CONFIGURATION.md: remove or correct unsupported setting {key}")

    pages = {name: (root / name).read_text() for name in ENTRY_POINTS}
    for name, page in pages.items():
        intro = prose("\n".join(page.splitlines()[:8])).partition("\n## ")[0]
        if not re.search(r"\[[^\]]+\]\((?:\./)?CONFIGURATION\.md\)", intro):
            errors.append(f"{name}: link CONFIGURATION.md in the first eight lines before installation")
        for variable in re.findall(r"\b([A-Z][A-Z0-9_]+)=", page):
            if variable not in INTERNAL and variable != "RSA_PUBLIC_KEY":  # Snowflake SQL field
                required.setdefault(variable, root / name)

    for directory in skill_dirs(root / "skills"):
        path = directory / "SKILL.md"
        metadata, _ = parse_frontmatter(path) or ({}, "")
        for requirement in metadata.get("requires", []):
            if isinstance(requirement, dict) and "env" in requirement:
                required.setdefault(requirement["env"], path)
        declared = set(FLAG.findall(metadata.get("argument-hint", "")))
        for flag in sorted(declared - flags.get(directory.name, set())):
            errors.append(f"{path.relative_to(root)}: add {flag} to the {directory.name} row in CONFIGURATION.md")

    template = root / "project-template/.claude/settings.json"
    for key in settings_keys(json.loads(template.read_text())):
        required.setdefault(key, template)
    guide = root / "SETUP_GUIDE.md"
    for _, block in re.findall(r"^ *(```|~~~)json *\n(.*?)^ *\1", pages[guide.name], re.M | re.S):
        example = json.loads(block)
        if not isinstance(example, dict) or {"ts", "data"} <= example.keys() or {"owner", "plugins"} <= example.keys():
            continue  # A telemetry event or marketplace manifest, not host settings.
        for key in settings_keys(example):
            required.setdefault(key, guide)

    for key in sorted(required.keys() - documented):
        errors.append(f"{required[key].relative_to(root)}: add a CONFIGURATION.md row for {key}")
    return errors


if __name__ == "__main__":
    findings = check(Path(__file__).resolve().parents[1])
    for finding in findings:
        print(finding, file=sys.stderr)
    sys.exit(bool(findings))
