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
HELP_LINE = (
    "**Help:** If the arguments are `--help`, alone or with only this skill's own verbs and options, "
    "read [help.md](./help.md), reply with it as written and stop. Start nothing."
)
# A skill reads its help file without a permission prompt under any of these, or under HELP_READ.
ANY_READ = {"Read", "Read(*)"}
HELP_READ = "Read(//**/skills/{name}/help.md)"
MARKUP = re.compile(
    r"<!--.*?(?:-->|\Z)"
    r"|^ *(?P<backticks>`{3,}).*?(?:^ *(?P=backticks)`*[ \t]*$|\Z)"
    r"|^ *(?P<tildes>~{3,}).*?(?:^ *(?P=tildes)~*[ \t]*$|\Z)"
    r"|(?<!`)(?P<ticks>`+)(?!`).*?(?<!`)(?P=ticks)(?!`)",
    re.M | re.S,
)
CONFIG_LINK = re.compile(r"(?<![!\\])\[(?!\s*\])[^\[\]]+\]\((?:\./)?CONFIGURATION\.md\)")


def prose(text: str, *, keep_inline: bool = False) -> str:
    """Mask examples and comments before slicing so physical line numbers survive."""
    def mask(match):
        if match["ticks"] and keep_inline:
            return match[0]
        # Inline code can label a visible link, but cannot contain one.
        return ("code" if match["ticks"] else " ") + "\n" * match[0].count("\n")

    return MARKUP.sub(mask, text)


def has_intro_link(page: str) -> bool:
    for line in prose(page).splitlines()[:8]:
        if re.match(r"^ {0,3}##(?:\s|$)", line):
            break
        if not line.startswith(("    ", "\t")) and CONFIG_LINK.search(line):
            return True
    return False


def table_rows(text: str):
    """A three-cell header and divider start a contiguous run of pipe rows."""
    header = in_table = False
    for line in prose(text, keep_inline=True).splitlines():
        if not line.startswith("|") or not line.endswith("|"):
            header = in_table = False
            continue
        cells = [cell.strip() for cell in line[1:-1].split("|")]
        complete = len(cells) == 3 and all(cells)
        if not in_table:
            divider = complete and all(re.fullmatch(r":?-+:?", cell) for cell in cells)
            in_table = header and divider
            header = complete and not divider
        elif complete:
            yield cells


def inventory(text: str) -> tuple[set[str], dict[str, set[str]]]:
    """Only complete three-column rows count. Prose, examples and cross-references do not."""
    settings = set()
    flags = {}
    for key, options, _ in table_rows(text):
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


def section(text: str, heading: str) -> list[str]:
    """Lines under a `## heading`, up to the next one."""
    return text.partition(f"\n## {heading}\n")[2].split("\n## ", 1)[0].splitlines()


def check_help(root: Path, directory: Path, options: set[str], allowed: list | str) -> list[str]:
    """A skill with a help.md or the help line needs both, and help that matches its options."""
    name = directory.name
    path, page = directory / "SKILL.md", directory / "help.md"
    lines = prose(path.read_text(), keep_inline=True).splitlines()
    if not page.is_file() and HELP_LINE not in lines:
        return []
    errors = []
    source = path.relative_to(root)
    if lines.count(HELP_LINE) != 1:
        errors.append(f"{source}: {name} needs the help line exactly once")
    elif any(line.startswith("> **Codex:**") for line in lines[:lines.index(HELP_LINE)]):
        errors.append(f"{source}: move the {name} help line above the Codex line")
    if not page.is_file():
        return [*errors, f"{source}: {name} has the help line but no help.md"]
    if isinstance(allowed, str):
        allowed = [item.strip() for item in allowed.split(",")]
    own = HELP_READ.format(name=name)
    if not ({*ANY_READ, own} & set(allowed)):
        errors.append(f"{source}: add '{own}' to the {name} allowed-tools")

    text, target = page.read_text(), page.relative_to(root)
    command = f"/claudna:{name}"
    examples = [line for line in section(text, "Examples") if line and not line.startswith("```")]
    if not 2 <= len(examples) <= 3 or any(line.split()[:1] != [command] for line in examples):
        errors.append(f"{target}: {name} needs two or three examples, each starting with {command}")
    listed = {flag for line in section(text, "Options") if line.startswith("|")
              for flag in FLAG.findall(line.split("|")[1])}
    options = options - {"--help"}
    errors += [f"{target}: add an Options row for {flag} to the {name} help" for flag in sorted(options - listed)]
    errors += [f"{target}: the {name} help names unknown option {flag}"
               for flag in sorted(set(FLAG.findall(text)) - options - {"--help"})]
    return errors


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
        if not has_intro_link(page):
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
        errors.extend(check_help(root, directory, declared | flags.get(directory.name, set()),
                                 metadata.get("allowed-tools") or []))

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
