#!/usr/bin/env python3
"""Safe bundled entry point; never import a helper from the caller's project."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from claudna.delegation import main, simplify_input  # noqa: E402

if __name__ == "__main__":
    if sys.argv[1:2] == ["simplify-input"]:
        raise SystemExit(simplify_input(*sys.argv[2:]))
    raise SystemExit(main())
