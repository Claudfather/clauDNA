"""The Claude marketplace entry names an HTTPS address; a release only pins it."""

from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from package_release import pinned_descriptor  # noqa: E402

ENTRY = ".claude-plugin/marketplace.json"


def shipped() -> bytes:
    return (ROOT / ENTRY).read_bytes()


def test_the_shipped_entry_names_an_https_address():
    source = json.loads(shipped())["plugins"][0]["source"]
    assert source == {"source": "url", "url": "https://github.com/Claudfather/clauDNA.git"}


def test_the_release_descriptor_differs_by_the_pin_alone():
    commit = "0" * 40
    expected = json.loads(shipped())
    expected["plugins"][0]["source"]["sha"] = commit
    assert pinned_descriptor({ENTRY: ("100644", shipped())}, commit) == expected
