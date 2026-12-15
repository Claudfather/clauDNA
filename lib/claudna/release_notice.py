"""Best-effort stable release reminder shared by Claude Code and Codex startup."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

from claudna.session_store.fsio import atomic_write_json, ensure_dir, exclusive_lock, read_json

PACKAGE = Path(__file__).resolve().parents[2]
DAY = 24 * 60 * 60
HOSTS = ("claude", "codex")


def _version(value: object) -> tuple[int, ...] | None:
    if not isinstance(value, str) or len(value) > 40:
        return None
    parts = value.removeprefix("v").split(".")
    if len(parts) != 3 or not all(re.fullmatch(r"0|[1-9][0-9]*", part) for part in parts):
        return None
    return tuple(map(int, parts))


def _latest_tag() -> str | None:
    try:
        result = subprocess.run(
            ["gh", "release", "view", "--repo", "github.com/Claudfather/clauDNA",
             "--json", "tagName,isDraft,isPrerelease"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={**os.environ, "GH_PROMPT_DISABLED": "1"}, timeout=2, check=True,
        )
        release = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if not isinstance(release, dict) or release.get("isDraft") is not False or release.get("isPrerelease") is not False:
        return None
    tag = release.get("tagName")
    return tag if _version(tag) else None


def _recent(timestamp: object, now: int) -> bool:
    return type(timestamp) is int and 0 <= now - timestamp < DAY


def release_notice(root: Path, host: str) -> str | None:
    """Cache failures too. A second startup never waits on the network lock."""
    if host not in HOSTS:
        return None
    manifest = read_json(PACKAGE / f".{host}-plugin" / "plugin.json")
    installed = manifest.get("version") if isinstance(manifest, dict) else None
    current = _version(installed)
    if current is None:
        return None

    path = ensure_dir(root) / "release-check.json"
    with exclusive_lock(root / ".release-check.lock", blocking=False) as acquired:
        if not acquired:
            return None
        now = int(time.time())
        cache = read_json(path)
        if not isinstance(cache, dict):
            cache = {}
        refresh = not _recent(cache.get("checked_at"), now)
        if refresh:
            cache = {h: cache[h] for h in HOSTS if _recent(cache.get(h), now)}
            cache.update(checked_at=now, tag=_latest_tag())
        tag = cache.get("tag")
        latest = _version(tag)
        notice = None
        if latest and latest > current and not _recent(cache.get(host), now):
            cache[host] = now
            notice = f"clauDNA {installed} loaded, stable release {tag} available."
        if refresh or notice:
            atomic_write_json(path, cache)
        return notice
