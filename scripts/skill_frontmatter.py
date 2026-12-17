"""Strict frontmatter parsing shared by maintainer validators."""

from __future__ import annotations

from pathlib import Path

import yaml


class FrontmatterError(ValueError):
    """Invalid YAML syntax or a non-mapping frontmatter document."""


class _UniqueKeysLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep=deep)
        if len(mapping) != len(node.value):
            raise FrontmatterError("duplicate frontmatter key")
        return mapping


def parse_frontmatter(path: Path) -> tuple[dict, str] | None:
    """Return (frontmatter, body), None if absent, or raise FrontmatterError.

    FrontmatterError remains a ValueError for existing strict callers. Lenient
    callers can catch it without hiding file, decoding or YAML-constructor errors.
    """
    return parse_frontmatter_text(path.read_text())


def parse_frontmatter_text(text: str, *, unique: bool = False) -> tuple[dict, str] | None:
    """Parse previously read text. Policy translation requires unambiguous keys."""
    if not text.startswith("---"):
        return None
    lines = text.splitlines(keepends=True)
    end = None
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            end = i
            break
    if end is None:
        return None
    frontmatter_text = "".join(lines[1:end])
    body = "".join(lines[end + 1 :])
    try:
        data = yaml.load(frontmatter_text, Loader=_UniqueKeysLoader if unique else yaml.SafeLoader) or {}
    except yaml.YAMLError as e:
        raise FrontmatterError(f"frontmatter YAML parse error: {e}")
    if not isinstance(data, dict):
        raise FrontmatterError("frontmatter is not a YAML mapping")
    return data, body
