"""Build in-memory skill discovery fixtures for isolated, untrusted host probes.

Development only. The returned project-relative files are not an installable
distribution. Never copy them into a working project or execute their workflows.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from claudna.package_support.catalog import bundled, load  # noqa: E402

ROOTS = {
    "grok-build": ".grok/plugins/claudna",
    "antigravity-cli": ".agents/plugins/claudna",
    "muse-code": ".agents",
}
ANTIGRAVITY_BODY_BYTES = 24_000


def split_long_entries(files: dict[str, bytes]) -> None:
    """Antigravity truncates long bodies. Keep the full procedure beside its entry."""
    for path, content in list(files.items()):
        if not path.endswith("/SKILL.md") or path.count("/") != 2:
            continue
        header, delimiter, body = content.partition(b"\n---\n")
        if not header.startswith(b"---\n") or not delimiter:
            raise ValueError("missing skill frontmatter")
        if len(body) <= ANTIGRAVITY_BODY_BYTES:
            continue
        sibling = path.removesuffix("SKILL.md") + "workflow.md"
        if sibling in files:
            raise ValueError("workflow companion collision")
        files[sibling] = body
        files[path] = header + delimiter + (
            b"\nRead the entire sibling file `workflow.md` before starting. "
            b"If unavailable or incomplete, stop. Pass the user's arguments unchanged.\n"
        )


def discovery_files(root: Path, host: str, *, skill: str | None = None) -> dict[str, bytes]:
    """Default to shared workflows. Allow narrow, explicit host probes without activation."""
    if host not in ROOTS:
        raise ValueError("unsupported probe host")
    catalog = load(root)
    names = set.intersection(*(set(entry["skills"]) for entry in catalog["hosts"].values()))
    if skill is not None:
        if host == "grok-build" and "delegate" in catalog["skills"]:
            names.add("delegate")
        if skill not in names:
            raise ValueError("skill outside discovery scope")
        names = {skill}
    names.add("_shared")
    files = {path: bundled(root, path).read_bytes() for path in catalog["sources"]
             if path.startswith("skills/") and path.split("/")[1] in names}
    if host != "muse-code":
        manifest = {"name": "claudna", "version": catalog["package_version"],
                    "description": "Discovery fixture only. Do not run workflows."}
        if host == "antigravity-cli":
            split_long_entries(files)
            manifest["$schema"] = "https://antigravity.google/schemas/v1/plugin.json"
        files["plugin.json"] = json.dumps(manifest).encode()
    return {f"{ROOTS[host]}/{path}": data for path, data in files.items()}


# Personal skill discovery is independent of project plugin registration.
# The fixture is inert. Never run the parent router or a vault command.
STATUS_ROOTS = {
    "grok-build-cli-personal": ".grok/skills",
    "muse-code-personal": ".agents/skills",
    "gemini-cli-personal": ".gemini/skills",
    "gemini-cli-extension": ".gemini/extensions/claudna",
    "antigravity-cli-plugin": ".gemini/config/plugins/claudna",
}
STATUS_SOURCES = {
    "skills/claudron/status.md": "claudna-status/status.md",
    **{f"skills/_shared/{name}.md": f"_shared/{name}.md" for name in
       ("claudron-engine", "infra-cli-contract", "documentation-standard", "orchestration-guide")},
}
STATUS_ENTRY = b"""---
name: claudna-status
description: Inert fixture for checking clauDNA status resource discovery.
---
Stop here. Do not run commands, read a vault or invoke another workflow.
"""


def status_files(root: Path) -> dict[str, bytes]:
    """One generated instruction plus five unchanged data files. No permissions."""
    from package_release import require, safe_path

    router = bundled(root, "skills/claudron/SKILL.md").read_text(encoding="utf-8")
    routes = [line.split("|")[1:-1] for line in router.splitlines() if line.startswith("| `status` |")]
    require(len(routes) == 1 and len(routes[0]) == 3 and routes[0][-1].strip() == "`status.md`",
            "missing or ambiguous status route")
    files = {"claudna-status/SKILL.md": STATUS_ENTRY}
    for source, target in STATUS_SOURCES.items():
        safe_path(target)
        require(target.casefold() not in {name.casefold() for name in files}, "fixture collision")
        files[target] = bundled(root, source).read_bytes()
    return dict(sorted(files.items()))


def status_projection(root: Path, surface: str) -> tuple[dict[str, bytes], dict[str, str]]:
    """Render one discovery layout. Never register, trust or activate a host."""
    if surface not in STATUS_ROOTS:
        raise ValueError("unsupported discovery surface")
    files = status_files(root)
    if surface.endswith("-personal"):
        return files, dict(STATUS_SOURCES)
    files = {"skills/" + path: data for path, data in files.items()}
    metadata = {"name": "claudna", "version": load(root)["package_version"],
                "description": "Inert discovery fixture. Do not run workflows."}
    if surface == "antigravity-cli-plugin":
        split_long_entries(files)
        metadata["$schema"] = "https://antigravity.google/schemas/v1/plugin.json"
        manifest = "plugin.json"
    elif surface == "gemini-cli-extension":
        manifest = "gemini-extension.json"
    else:
        raise ValueError("unsupported discovery surface")
    files[manifest] = json.dumps(metadata, sort_keys=True).encode()
    return dict(sorted(files.items())), {src: "skills/" + dest for src, dest in STATUS_SOURCES.items()}


def status_fixture(output: Path, receipt_sha256: str, *, surface: str) -> tuple[dict[str, bytes], dict]:
    """Derive a disk expectation from an independently selected release receipt."""
    from package_release import file_receipt, require
    from qualify_package import verify_package

    require(bool(receipt_sha256), "missing parent pin")
    parent = verify_package(output, expected_receipt_sha256=receipt_sha256)
    files, sources = status_projection(output / "package", surface)
    members = file_receipt({name: ("100644", data) for name, data in files.items()})
    for source, target in sources.items():
        require(parent["files"].get(source) == members[target], "fixture source mismatch")
    return files, {
        "parent": {"commit": parent["commit"], "archive_sha256": parent["archive"]["sha256"],
                   "receipt_sha256": receipt_sha256},
        "surface": surface, "root": STATUS_ROOTS[surface],
        "transform": "inert-status/2", "generated": sorted(set(files) - set(sources.values())),
        "sources": sources, "files": members,
    }


def verify_status_fixture(output: Path, receipt_sha256: str, home: Path, expected_sha256: str, *, surface: str) -> dict:
    """Compare a disposable home's entire skills tree. Never accept this as a native observation."""
    from package_release import require
    from qualify_package import snapshot_digest

    _, expected = status_fixture(output, receipt_sha256, surface=surface)
    require(snapshot_digest(expected) == expected_sha256, "unexpected fixture selection")
    return _check_status_tree(home, expected["root"], expected["files"])


def _check_status_tree(home: Path, directory: str, members: dict) -> dict:
    from package_release import file_receipt, require
    from qualify_package import read_tree

    require(home.is_dir() and not home.is_symlink(), "invalid private home")
    base = bundled(home, directory, directory=True)
    actual = read_tree(base)
    require(file_receipt(actual) == members, "fixture member mismatch")
    for name in actual:
        require((base / name).stat().st_nlink == 1, "linked fixture member")
    folders = {str(path.relative_to(base)) for path in base.rglob("*") if path.is_dir()}
    parents = {str(parent) for name in actual for parent in Path(name).parents if parent != Path(".")}
    require(folders == parents, "unexpected fixture directory")
    return {"disk": "match", "native": "unknown"}
