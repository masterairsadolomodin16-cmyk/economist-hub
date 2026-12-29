"""The always-on host - the GitHub Actions workflows.

The workflows are the runner that stays awake when the laptop does not.  They
are read as text rather than parsed as YAML, so the test needs no extra
dependency, and it asserts the things that actually matter: that the
schedule exists, that the secrets are wired, that each channel is run by
exactly one workflow, and that the store seeds itself on a cold runner.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def _read(name: str) -> str:
    path = WORKFLOWS / name
    assert path.is_file(), f"the workflow is missing: {path}"
    return path.read_text(encoding="utf-8")


def test_the_discord_workflow_is_scheduled():
    text = _read("discord_bot.yml")
    assert "schedule:" in text
    assert "cron:" in text
    assert "runs-on: ubuntu-latest" in text


def test_the_discord_workflow_carries_the_three_secrets():
    text = _read("discord_bot.yml")
    for secret in ("secrets.FRED_API_KEY", "secrets.WEBHOOK_URL", "secrets.DISCORD_WEBHOOK_URL"):
        assert secret in text, f"the workflow must read {secret}"


def test_the_discord_workflow_runs_the_bot_and_both_briefs():
    text = _read("discord_bot.yml")
    assert "pipelines.econ_bot" in text
    assert "pipelines.session_alerts --session tokyo" in text
    assert "pipelines.session_alerts --session newyork" in text


def test_the_discord_workflow_does_not_poll_the_calendar():
    """The calendar belongs to macro_sync.yml: two pollers post twice."""
    text = _read("discord_bot.yml")
    assert "--mode calendar" not in text


def test_the_discord_workflow_seeds_an_empty_store():
    text = _read("discord_bot.yml")
    assert "--mode macro --full-history" in text
    assert "--mode history --history-years 12" in text


def test_the_data_workflow_still_owns_the_calendar_poll():
    text = _read("macro_sync.yml")
    assert "--mode calendar" in text
    assert "secrets.WEBHOOK_URL" in text


def test_the_workflows_carry_the_database_forward():
    """The delivery log lives in the store, so it has to survive the run."""
    text = _read("discord_bot.yml")
    assert "actions/cache" in text
    assert "git add -f data/economist_hub.db" in text
