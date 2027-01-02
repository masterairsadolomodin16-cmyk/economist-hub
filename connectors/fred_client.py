"""FRED (Federal Reserve Economic Data) connector.

Fetches full observation history *and* the real-time vintage of every series so
the hub can distinguish a brand new print from a revision of an existing one.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Sequence

from config import Settings, get_settings
from connectors.base import HttpClient, load_json_file

LOGGER = logging.getLogger(__name__)

SOURCE = "fred"

#: The label of a pull that was served from the bundled offline fixture.
#: It carries the ``fixture`` token, so ``classify_tier`` reads it as the
#: simulated tier and never as an official pull.
FIXTURE_SOURCE = "fred-fixture"


def series_source(
    observations: Sequence[dict[str, Any]],
    *,
    offline: bool = False,
    configured: bool = True,
    default: str = SOURCE,
) -> str:
    """The label that tells where a batch of observations came from.

    The client marks every observation it served from the bundled fixture, so
    a per-series fallback (no API key, an offline run) is disclosed even when
    the client as a whole is live.  A batch without that mark came from the
    live feed.
    """
    for obs in observations:
        if obs.get("from_fixture"):
            return FIXTURE_SOURCE
    if offline or not configured:
        return FIXTURE_SOURCE
    return default


@dataclass
class FetchedSeries:
    """One series: its metadata plus the observations that were downloaded."""

    series_id: str
    observations: list[dict[str, Any]] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    source: str = SOURCE
    from_fixture: bool = False

    @property
    def latest(self) -> dict[str, Any] | None:
        for obs in reversed(self.observations):
            if obs.get("value") is not None:
                return obs
        return None


class FredClient:
    """Thin wrapper over the public FRED API."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        settings: Settings | None = None,
        base_url: str | None = None,
        http: HttpClient | None = None,
        offline: bool | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.api_key = api_key or self.settings.fred_api_key
        self.base_url = (base_url or self.settings.fred_base_url).rstrip("/")
        self.offline = self.settings.offline if offline is None else offline
        self.http = http or HttpClient(
            timeout=self.settings.http_timeout,
            retries=self.settings.http_retries,
            user_agent=self.settings.user_agent,
        )

    # ------------------------------------------------------------------
    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def _fixture_path(self, series_id: str):
        return self.settings.fixtures_dir / "fred" / f"{series_id}.json"

    # ------------------------------------------------------------------
    def series_info(self, series_id: str) -> dict[str, Any] | None:
        """Metadata for a series (title, units, frequency, ...)."""
        if self.offline or not self.configured:
            payload = load_json_file(self._fixture_path(series_id))
            if isinstance(payload, dict):
                meta = payload.get("meta") or {}
                if meta:
                    return meta
                series = payload.get("seriess")
                if series:
                    return series[0]
            return None

        payload = self.http.get_json(
            f"{self.base_url}/series",
            params={"series_id": series_id, "api_key": self.api_key, "file_type": "json"},
        )
        if not isinstance(payload, dict):
            return None
        series = payload.get("seriess") or []
        return series[0] if series else None

    # ------------------------------------------------------------------
    def observations(
        self,
        series_id: str,
        *,
        realtime_start: str | None = None,
        realtime_end: str | None = None,
        observation_start: str | None = None,
    ) -> list[dict[str, Any]]:
        """Observation history for a series.

        ``realtime_start``/``realtime_end`` select a specific FRED vintage
        (ALFRED style).  The default (today) returns the current vintage, which
        is what revision detection compares against.
        """
        if self.offline or not self.configured:
            return self._fixture_observations(series_id)

        params: dict[str, Any] = {
            "series_id": series_id,
            "api_key": self.api_key,
            "file_type": "json",
            "sort_order": "asc",
        }
        if realtime_start:
            params["realtime_start"] = realtime_start
        if realtime_end:
            params["realtime_end"] = realtime_end
        if observation_start:
            params["observation_start"] = observation_start

        payload = self.http.get_json(f"{self.base_url}/series/observations", params=params)
        if not isinstance(payload, dict):
            LOGGER.warning("[fred] no observations returned for %s", series_id)
            return []
        return self._parse_observations(payload, series_id, realtime_start)

    def _fixture_observations(self, series_id: str) -> list[dict[str, Any]]:
        payload = load_json_file(self._fixture_path(series_id))
        if not isinstance(payload, dict):
            return []
        observations = self._parse_observations(payload, series_id, None)
        # The mark tells the caller that these numbers are a recorded
        # fixture, not a pull from the live feed.
        for obs in observations:
            obs["from_fixture"] = True
        return observations

    @staticmethod
    def _parse_observations(
        payload: dict[str, Any], series_id: str, realtime_start: str | None
    ) -> list[dict[str, Any]]:
        vintage = realtime_start or payload.get("realtime_start") or date.today().isoformat()
        observations: list[dict[str, Any]] = []
        for item in payload.get("observations", []) or []:
            raw_value = item.get("value")
            if raw_value in (None, "", "."):
                value = None
            else:
                try:
                    value = float(raw_value)
                except (TypeError, ValueError):
                    value = None
            observations.append(
                {
                    "obs_date": item.get("date"),
                    "value": value,
                    "vintage_date": vintage,
                    "series_id": series_id,
                }
            )
        return observations

    # ------------------------------------------------------------------
    def fetch_series(
        self,
        series_id: str,
        *,
        realtime_start: str | None = None,
        realtime_end: str | None = None,
        observation_start: str | None = None,
        with_meta: bool = True,
    ) -> FetchedSeries:
        """Fetch one series (observations + optional metadata).

        ``observation_start`` skips the observations before that date, which is
        how an incremental pull avoids re-requesting the whole history.
        """
        observations = self.observations(
            series_id,
            realtime_start=realtime_start,
            realtime_end=realtime_end,
            observation_start=observation_start,
        )
        meta = self.series_info(series_id) if with_meta else {}
        from_fixture = self.offline or not self.configured
        return FetchedSeries(
            series_id=series_id,
            observations=observations,
            meta=meta or {},
            source=FIXTURE_SOURCE if from_fixture else SOURCE,
            from_fixture=from_fixture,
        )

    def fetch_many(
        self,
        series_ids: Sequence[str] | None = None,
        *,
        realtime_start: str | None = None,
        realtime_end: str | None = None,
        with_meta: bool = True,
    ) -> list[FetchedSeries]:
        """Fetch several series, skipping (but reporting) individual failures."""
        ids = list(series_ids or self.settings.fred_series)
        results: list[FetchedSeries] = []
        for series_id in ids:
            try:
                fetched = self.fetch_series(
                    series_id,
                    realtime_start=realtime_start,
                    realtime_end=realtime_end,
                    with_meta=with_meta,
                )
            except Exception as exc:  # noqa: BLE001 - one bad series must not stop the run
                LOGGER.warning("[fred] %s failed: %s", series_id, exc)
                continue
            if fetched.observations:
                results.append(fetched)
            else:
                LOGGER.warning("[fred] %s returned no observations", series_id)
        return results
