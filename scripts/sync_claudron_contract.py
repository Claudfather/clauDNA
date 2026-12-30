#!/usr/bin/env python3
"""Refresh (or check) clauDNA's copy of Claudron's machine-readable contract.

``contracts/claudron.json`` is ``claudron contract --json``'s payload, kept
here so clauDNA's mirrors of it (each memory home's sections, the
capabilities harvest gates on, the summary schema's home enum) are checked on
every run of the suite, with no engine installed
(``tests/test_claudron_contract.py``). ``contracts/claudron.ref`` names the
Claudron release the copy was taken from, which clauDNA's contract CI leg
installs (``make deps-contract``) and checks the copy against.

    python3 scripts/sync_claudron_contract.py --ref vX.Y.Z  # move to the installed release
    python3 scripts/sync_claudron_contract.py --check       # exit 1 if the copy differs from it

Install the Claudron release you are moving to, then run it with that
release's tag: it writes the contract, ``contracts/claudron.ref`` and the
version in the install lines (``INSTALL_PAGES``), and re-renders output-guide
§3's status table from the new contract
(``scripts/check_schema_drift.py``). Commit the result with whatever the move
changes on this side; ``make check`` names the mirrors that have to follow.
``.github/workflows/claudron-release.yml`` does this on its own when Claudron
releases.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = REPO_ROOT / "contracts" / "claudron.json"
REF = REPO_ROOT / "contracts" / "claudron.ref"
#: The pages that print the line that installs Claudron. The version in it follows ``REF``.
INSTALL_PAGES = ("README.md", "skills/using-claudna/SKILL.md")


def installed_contract(claudron: str) -> dict:
    """The installed engine's ``contract --json`` payload. Raises ``RuntimeError`` with the reason."""
    try:
        proc = subprocess.run([claudron, "contract", "--json"], capture_output=True, text=True, timeout=30)
        envelope = json.loads(proc.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise RuntimeError(f"`{claudron} contract --json` failed: {exc}") from exc
    if not (isinstance(envelope, dict) and envelope.get("ok") and envelope.get("command") == "contract"
            and isinstance(envelope.get("data"), dict)):
        raise RuntimeError(f"`{claudron} contract --json` gave no contract (exit {proc.returncode}); "
                           "it needs Claudron 0.9 or later")
    return envelope["data"]


def render(contract: dict) -> str:
    return json.dumps(contract, indent=2) + "\n"


def moved_pages(ref: str) -> dict[Path, str]:
    """Each install page's text with ``ref`` in its line. Raises ``RuntimeError`` naming a page without one."""
    moved = {}
    for name in INSTALL_PAGES:
        page = REPO_ROOT / name
        text, found = re.subn(r"(?<=Claudfather/Claudron\.git@)[^'\s]+", ref, page.read_text(encoding="utf-8"))
        if not found:
            raise RuntimeError(f"{name} has no line that installs Claudron (…Claudfather/Claudron.git@<tag>); "
                               "nothing was written")
        moved[page] = text
    return moved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare only; exit 1 on a difference")
    parser.add_argument("--ref", help="the installed release's tag (vX.Y.Z): also write contracts/claudron.ref "
                        "and the install lines, and re-render output-guide §3")
    parser.add_argument("--claudron", default=os.environ.get("CLAUDNA_CLAUDRON_BIN") or "claudron",
                        help="the claudron binary (default: $CLAUDNA_CLAUDRON_BIN, else claudron on PATH)")
    args = parser.parse_args(argv)
    if args.ref is not None and (args.check or not re.fullmatch(r"v\d+\.\d+\.\d+", args.ref)):
        parser.error("--ref takes a release tag (vX.Y.Z) and doesn't go with --check")
    try:
        text = render(installed_contract(args.claudron))
        pages = moved_pages(args.ref) if args.ref else {}
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.check:
        if SNAPSHOT.is_file() and SNAPSHOT.read_text(encoding="utf-8") == text:
            print(f"ok: {SNAPSHOT.relative_to(REPO_ROOT)} matches the installed engine")
            return 0
        print(f"{SNAPSHOT.relative_to(REPO_ROOT)} differs from the installed engine's contract; "
              "run scripts/sync_claudron_contract.py", file=sys.stderr)
        return 1
    SNAPSHOT.parent.mkdir(exist_ok=True)
    SNAPSHOT.write_text(text, encoding="utf-8")
    if args.ref is None:
        print(f"wrote {SNAPSHOT.relative_to(REPO_ROOT)}; rerun with --ref <the installed release's tag> "
              "to move the pin and the install lines and re-render output-guide §3")
        return 0
    REF.write_text(args.ref + "\n", encoding="utf-8")
    for page, moved in pages.items():
        page.write_text(moved, encoding="utf-8")
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import check_schema_drift

    errors = check_schema_drift.write(REPO_ROOT)
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        return 1
    print(f"wrote {SNAPSHOT.relative_to(REPO_ROOT)}, {REF.relative_to(REPO_ROOT)} ({args.ref}), "
          f"the install lines in {' and '.join(INSTALL_PAGES)}, and output-guide §3")
    return 0


if __name__ == "__main__":
    sys.exit(main())
