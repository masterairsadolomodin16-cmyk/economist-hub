"""The revision trail - a print that changes must never erase the print it replaced.

FRED republishes an observation on the day it first published it more often
than one would like.  The store keeps every print: the original and the
revision of the same day sit side by side, and the reading follows the
newest one.
"""

from __future__ import annotations

import pytest

from db.database import Database


def _obs(value: float, obs_date: str = "2026-11-01"):
    return [{"obs_date": obs_date, "value": value}]


def test_a_same_day_revision_keeps_the_original_print(db: Database):
    """The original print is not overwritten by the revision of the same day."""
    db.upsert_macro_observations("CPIAUCSL", _obs(315.4), vintage_date="2026-12-08")

    result = db.upsert_macro_observations(
        "CPIAUCSL", _obs(316.1), vintage_date="2026-12-08"
    )

    assert result.revised_observations == 1
    prints = db.macro_vintages("CPIAUCSL", "2026-11-01")
    assert len(prints) == 2
    assert prints[0]["value"] == pytest.approx(315.4)
    assert prints[1]["value"] == pytest.approx(316.1)
    assert prints[0]["revision_seq"] == 0
    assert prints[1]["revision_seq"] == 1


def test_a_later_revision_is_a_new_vintage(db: Database):
    db.upsert_macro_observations("CPIAUCSL", _obs(315.4), vintage_date="2026-12-08")

    result = db.upsert_macro_observations(
        "CPIAUCSL", _obs(316.1), vintage_date="2026-12-15"
    )

    assert result.revised_observations == 1
    prints = db.macro_vintages("CPIAUCSL", "2026-11-01")
    assert [print["vintage_date"] for print in prints] == ["2026-12-08", "2026-12-15"]
    assert prints[0]["revision_seq"] == 0
    assert prints[1]["revision_seq"] == 0


def test_the_history_follows_the_newest_print(db: Database):
    """A revised series must read as the revision, not as the first print."""
    db.upsert_macro_observations("CPIAUCSL", _obs(315.4), vintage_date="2026-12-08")
    db.upsert_macro_observations("CPIAUCSL", _obs(316.1), vintage_date="2026-12-15")

    history = db.macro_history("CPIAUCSL")

    assert len(history) == 1
    assert history[0]["value"] == pytest.approx(316.1)
    assert history[0]["vintage_date"] == "2026-12-15"


def test_the_history_follows_a_same_day_revision(db: Database):
    db.upsert_macro_observations("CPIAUCSL", _obs(315.4), vintage_date="2026-12-08")
    db.upsert_macro_observations("CPIAUCSL", _obs(316.1), vintage_date="2026-12-08")

    history = db.macro_history("CPIAUCSL")

    assert len(history) == 1
    assert history[0]["value"] == pytest.approx(316.1)


def test_the_latest_observation_follows_the_revision(db: Database):
    db.upsert_macro_observations("CPIAUCSL", _obs(315.4), vintage_date="2026-12-08")
    db.upsert_macro_observations("CPIAUCSL", _obs(316.1), vintage_date="2026-12-15")

    latest = db.latest_observation("CPIAUCSL")

    assert latest["value"] == pytest.approx(316.1)


def test_an_unchanged_print_is_not_duplicated(db: Database):
    """The same value must not be stored twice for one observation date."""
    db.upsert_macro_observations("CPIAUCSL", _obs(315.4), vintage_date="2026-12-08")

    result = db.upsert_macro_observations(
        "CPIAUCSL", _obs(315.4), vintage_date="2026-12-15"
    )

    assert result.unchanged_observations == 1
    assert result.new_observations == 0
    assert result.revised_observations == 0
    assert len(db.macro_vintages("CPIAUCSL", "2026-11-01")) == 1


def test_three_revisions_of_one_day_keep_every_print(db: Database):
    for value in (1.0, 2.0, 3.0):
        db.upsert_macro_observations(
            "CCLACBW027SBOG", _obs(value), vintage_date="2026-12-08"
        )

    prints = db.macro_vintages("CCLACBW027SBOG", "2026-11-01")

    assert [print["value"] for print in prints] == [1.0, 2.0, 3.0]
    assert [print["revision_seq"] for print in prints] == [0, 1, 2]
    assert db.macro_history("CCLACBW027SBOG")[0]["value"] == pytest.approx(3.0)


def test_the_migration_that_carries_the_sequence_is_available():
    """The change is a migration, so an existing store can reach it."""
    from db.migrations import MIGRATIONS_DIR, migration_files

    names = [path.stem for path in migration_files(MIGRATIONS_DIR)]
    assert "004_macro_revision_seq" in names
