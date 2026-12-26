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


@pytest.mark.parametrize("provider", ["modal", "vercel"])
def test_rollback_is_not_routed_to_a_new_deployment(provider):
    content = (ROOT / f"agents/{provider}-ops.md").read_text(encoding="utf-8")
    handoff = content.split("## Prerequisites")[0]
    assert f"`/claudna:{provider}`" in handoff
    rollback = next(s for s in handoff.split(".") if "rollback" in s.lower())
    assert "`deploy`" not in rollback
    assert "operator" in rollback


def test_vercel_saved_login_needs_no_external_timeout():
    content = (ROOT / "agents/vercel-ops.md").read_text(encoding="utf-8")
    before, probe, _ = content.partition("`vercel whoami </dev/null")
    assert probe and "VERCEL_TOKEN" in before and ".token" in before
    assert "10,000 ms" in content
    assert not re.search(r"\bg?timeout\s+\d", content)


@pytest.mark.parametrize("provider", ["modal", "vercel"])
def test_missing_logs_fall_back_to_existing_evidence(provider):
    content = (ROOT / f"agents/{provider}-ops.md").read_text(encoding="utf-8")
    fallback = content.split("## Prerequisites")[1].split("## Investigation Process")[0]
    assert "time window" in fallback and "redacted log" in fallback
    offline, live, _ = fallback.partition(f"Before querying {provider.title()}")
    assert live and "offline" in offline and "without requiring CLI access" in offline
    assert "Before any investigation" not in fallback
    assert "stop and ask" not in fallback


@pytest.mark.parametrize("provider", ["modal", "vercel"])
def test_evidence_is_scrubbed_before_reporting(provider):
    content = (ROOT / f"agents/{provider}-ops.md").read_text(encoding="utf-8")
    guidance = content.split("## Prerequisites")[0]
    assert "infra-cli-contract.md#6-output-conventions" in guidance
    assert "scripts/redact.py" in guidance
    assert "stderr" in guidance or "including errors" in guidance
    assert "redacted" in content.split("**Present evidence.**")[1].splitlines()[0]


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
