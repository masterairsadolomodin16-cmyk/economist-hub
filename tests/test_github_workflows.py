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


def test_the_vendor_workflow_fetches_the_pinned_build():
    """The one asset the connector cannot carry is fetched by the runner.

    The build has to be the revision the local copy carries, and the revision
    is checked before the commit - a changed upstream build must not slip in.
    """
    text = _read("vendor_assets.yml")
    assert "three@0.170.0" in text
    assert "REVISION = '170'" in text
    assert "static/vendor/three.module.js" in text
    assert "contents: write" in text


def test_the_vendor_workflow_only_runs_when_asked():
    """It is a publisher, not a scheduled job: it must not run on a timer."""
    text = _read("vendor_assets.yml")
    assert "workflow_dispatch:" in text
    assert "cron:" not in text
    assert "schedule:" not in text


def test_the_sync_workflow_runs_a_fast_refresh_every_five_minutes():
    """The readings must never be more than five minutes behind the print.

    The fast refresh is a *short* incremental pull: it finds every new print
    and every recent revision at a fraction of the traffic of a full pull.
    """
    text = _read("macro_sync.yml")
    assert 'cron: "*/5 * * * *"' in text
    assert "--fast" in text
    assert "--no-export-parquet" in text


def test_only_the_daily_refresh_commits_the_store():
    """A commit every five minutes would fill the repository with the store."""
    text = _read("macro_sync.yml")
    assert 'cron: "10 6 * * *"' in text
    assert "if: github.event.schedule == '10 6 * * *'" in text
    assert "git add data/economist_hub.db" in text


def test_the_two_workflows_share_one_store():
    """Both write the same database, so they must not run over each other."""
    sync = _read("macro_sync.yml")
    bot = _read("discord_bot.yml")
    assert "group: economist-hub-store" in sync
    assert "group: economist-hub-store" in bot
