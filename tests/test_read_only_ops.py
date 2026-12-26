"""Keep investigation examples separate from the gated deployment procedures."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
READ_ONLY = ("skills/modal/logs.md", "agents/modal-ops.md", "agents/vercel-ops.md")

# Scan tables and inline examples as well as shell blocks. These three documents
# have no gated sections. A confirmation belongs in the separate deploy verb.
MUTATION = re.compile(
    r"\bmodal\s+(?:deploy|run|serve|shell|app\s+(?:stop|rollback)|container\s+(?:exec|stop))\b"
    r"|\bvercel\s+(?:deploy|redeploy|promote|rollback|cache\s+(?:purge|invalidate))\b"
    r"|\b(?:modal|vercel)\s+(?:\w+\s+)?(?:delete|reset)\b|--full-refresh\b"
)


@pytest.mark.parametrize("path", READ_ONLY)
def test_investigation_commands(path):
    content = (ROOT / path).read_text(encoding="utf-8")
    assert not MUTATION.findall(content)


@pytest.mark.parametrize("example", [
    "```bash\nmodal deploy app.py\n```",
    "| Build failure | Run `MODAL_LOGLEVEL=DEBUG modal deploy` |",
    "MODAL_TRACEBACK=1 python -m modal run app.py",
    "modal app rollback example 3",
    "modal container exec id -- command",
    "modal volume delete data",
    "vercel cache purge --type data",
    "vercel cache invalidate --tag foo",
    "vercel rollback",
    "dbt run --full-refresh",
])
def test_mutating_examples_are_detected(example):
    assert MUTATION.search(example)
