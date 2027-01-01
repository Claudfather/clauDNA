#!/usr/bin/env python3
"""Deterministic credential redactor — the CLI (#548).

The patterns and ``redact_text`` live in ``lib/claudna/redact.py``, the runtime
home the session store imports; this script keeps the path skills call:

    python3 scripts/redact.py <findings-file>    # redact in place
    python3 scripts/redact.py < in > out         # stdin → stdout
    python3 scripts/redact.py --stop-if-masked <file>... && <command that posts them>
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from claudna.redact import MASK, PATTERNS, redact_text  # noqa: E402

__all__ = ["MASK", "PATTERNS", "main", "redact_text"]


def main() -> int:
    """Redact file arguments in place, or stdin → stdout when none are given.

    The in-place file form is the pipe-free invocation the review + subagent
    chains use: they already write findings to disk, so ``python3 redact.py
    <file>`` scrubs credentials without a shell pipe (orchestration-guide §7).

    Each file is handled on its own: one that cannot be read or written is
    reported and the rest are still redacted, and the exit status is non-zero
    if any failed. A file that is not valid UTF-8 is still redacted, its other
    bytes kept as they were. A symlink is refused rather than written through.
    A file that changed is named on stdout, so a caller knows before it posts it.

    With ``--stop-if-masked`` first, the exit status is 3 when a file was masked,
    so a command joined with ``&&`` doesn't start. It needs at least one file.
    """
    paths = sys.argv[1:]
    stop = paths[:1] == ["--stop-if-masked"]
    if stop:
        paths = paths[1:]
        if not paths:
            print("redact.py: --stop-if-masked needs a file", file=sys.stderr)
            return 2
    if not paths:
        sys.stdout.write(redact_text(sys.stdin.read()))
        return 0
    failed = masked = 0
    for path in paths:
        target = Path(path)
        try:
            if target.is_symlink():
                raise OSError("a symlink; not writing through it")
            text = target.read_text(encoding="utf-8", errors="surrogateescape")
            clean = redact_text(text)
            target.write_text(clean, encoding="utf-8", errors="surrogateescape")
            if clean != text:
                masked += 1
                print(f"redact.py: {path}: masked")
        except OSError as exc:
            failed += 1
            print(f"redact.py: {path}: not redacted ({exc.strerror or exc})", file=sys.stderr)
    if stop and masked:
        print("redact.py: stopped. Show the masked lines, never the value; run this again only after a yes")
    return 1 if failed else 3 if stop and masked else 0


if __name__ == "__main__":
    raise SystemExit(main())
