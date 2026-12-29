"""Cross-source de-duplication for economic calendar events.

Forex Factory publishes in Eastern Time while other feeds publish in UTC, so
identical events rarely match to the second.  The merge stage therefore:

1. canonicalises event names (synonyms + unit suffixes removed),
2. clusters events of the same currency whose release times are within a
   configurable tolerance,
3. produces one canonical row per real-world release, carrying the union of
   the contributing sources.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Sequence

from .models import CalendarEvent, impact_rank
from .surprise import compute_surprise

#: Names that mean the same release across providers.
SYNONYMS: dict[str, str] = {
    "nfp": "nonfarm payrolls",
    "non farm payrolls": "nonfarm payrolls",
    "non farm payrolls change": "nonfarm payrolls",
    "non farm payroll change": "nonfarm payrolls",
    "nonfarm payrolls": "nonfarm payrolls",
    "nonfarm payrolls change": "nonfarm payrolls",
    "nonfarm payroll change": "nonfarm payrolls",
    "change in nonfarm payrolls": "nonfarm payrolls",
    "payrolls": "nonfarm payrolls",
    "jobs": "nonfarm payrolls",
    "total nonfarm payrolls": "nonfarm payrolls",
    "cpi": "consumer price index",
    "core cpi": "core consumer price index",
    "pce price index": "pce price index",
    "ism manufacturing pmi": "ism manufacturing",
    "ism services pmi": "ism services",
    "chicago pmi": "chicago pmi",
    "s p global manufacturing pmi": "s p global manufacturing pmi",
    "jobless claims": "initial jobless claims",
    "initial claims": "initial jobless claims",
    "unemployment rate": "unemployment rate",
    "fed funds rate": "fed interest rate",
    "fomc rate decision": "fed interest rate",
}

#: Source preference when two sources describe the same event.
SOURCE_PRIORITY: dict[str, int] = {"forexfactory": 3, "investing": 2, "unknown": 1}


@dataclass
class MergedEvent:
    """A de-duplicated release, ready to be written to SQLite."""

    event_id: str
    event_key: str
    source: str
    sources: list[str]
    event_name: str
    currency: str
    release_time_utc: str
    impact: str | None
    impact_rank: int
    actual: float | None
    forecast: float | None
    previous: float | None
    surprise: float | None
    surprise_pct: float | None
    polarity_signal: str | None
    status: str
    unit: str | None
    source_event_id: str | None
    raw_actual: str | None = None
    raw_forecast: str | None = None
    raw_previous: str | None = None
    members: list[CalendarEvent] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "event_key": self.event_key,
            "source": self.source,
            "merged_sources": self.sources,
            "event_name": self.event_name,
            "currency": self.currency,
            "release_time_utc": self.release_time_utc,
            "impact": self.impact,
            "impact_rank": self.impact_rank,
            "actual": self.actual,
            "forecast": self.forecast,
            "previous": self.previous,
            "surprise": self.surprise,
            "surprise_pct": self.surprise_pct,
            "polarity_signal": self.polarity_signal,
            "status": self.status,
            "unit": self.unit,
            "source_event_id": self.source_event_id,
            "raw_actual": self.raw_actual,
            "raw_forecast": self.raw_forecast,
            "raw_previous": self.raw_previous,
        }


#: Frequency suffixes that identify *what* is measured rather than *which*
#: release it is, so they are matched separately from the event name.
FREQUENCY_TOKENS = {"mom", "yoy", "qoq"}


def canonical_name(name: str) -> str:
    """Canonical key for an event name across providers.

    The frequency suffix (``m/m`` -> ``mom``) is kept, but it is looked up in
    the synonym table separately so that "CPI m/m" and "Consumer Price Index
    MoM" collapse onto the same key while "CPI m/m" and "CPI y/y" stay apart.
    """
    from .surprise import canonical_event_name  # local import avoids a cycle

    canonical = canonical_event_name(name)
    parts = canonical.split()
    frequency = ""
    if parts and parts[-1] in FREQUENCY_TOKENS:
        frequency = parts.pop()
    base = SYNONYMS.get(" ".join(parts), " ".join(parts))
    return f"{base} {frequency}".strip()


def _parse_iso(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None


def event_id_for(currency: str, canonical: str, release_time_utc: str) -> str:
    """Stable id derived from the normalised (name, currency, time) key."""
    key = f"{currency.upper()}|{canonical}|{release_time_utc}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def _cluster(events: Sequence[CalendarEvent], tolerance_minutes: int) -> list[list[CalendarEvent]]:
    """Single-linkage clustering by currency + canonical name + time."""
    buckets: dict[tuple[str, str], list[CalendarEvent]] = {}
    for event in events:
        key = (event.currency.upper(), canonical_name(event.event_name))
        buckets.setdefault(key, []).append(event)

    clusters: list[list[CalendarEvent]] = []
    delta = timedelta(minutes=max(0, tolerance_minutes))
    for group in buckets.values():
        group.sort(key=lambda e: e.release_time_utc)
        current: list[CalendarEvent] = []
        anchor: datetime | None = None
        for event in group:
            stamp = _parse_iso(event.release_time_utc)
            if (
                current
                and anchor is not None
                and stamp is not None
                and stamp - anchor <= delta
            ):
                current.append(event)
                continue
            if current:
                clusters.append(current)
            current = [event]
            anchor = stamp
        if current:
            clusters.append(current)
    return clusters


def _pick_primary(cluster: Sequence[CalendarEvent]) -> CalendarEvent:
    """Prefer the record that carries an actual, then impact, then source rank."""

    def sort_key(event: CalendarEvent) -> tuple[int, int, int, str]:
        has_actual = 1 if event.actual is not None else 0
        rank = impact_rank(event.impact)
        priority = SOURCE_PRIORITY.get(event.source, 0)
        return (has_actual, rank, priority, event.release_time_utc)

    return sorted(cluster, key=sort_key, reverse=True)[0]


def merge_events(
    events: Iterable[CalendarEvent], tolerance_minutes: int = 90
) -> list[MergedEvent]:
    """Merge calendar events coming from one or more providers."""
    event_list = [e for e in events if e and e.release_time_utc]
    merged: list[MergedEvent] = []

    for cluster in _cluster(event_list, tolerance_minutes):
        primary = _pick_primary(cluster)
        sources = sorted({e.source for e in cluster if e.source})

        actual = next((e.actual for e in cluster if e.actual is not None), None)
        forecast = next((e.forecast for e in cluster if e.forecast is not None), None)
        previous = next((e.previous for e in cluster if e.previous is not None), None)
        unit = next((e.unit for e in cluster if e.unit), None)

        raw_actual = next((e.raw_actual for e in cluster if e.raw_actual), None)
        raw_forecast = next((e.raw_forecast for e in cluster if e.raw_forecast), None)
        raw_previous = next((e.raw_previous for e in cluster if e.raw_previous), None)

        canonical = canonical_name(primary.event_name)
        event_id = event_id_for(primary.currency, canonical, primary.release_time_utc)
        event_key = f"{primary.currency.upper()}|{canonical}|{primary.release_time_utc}"

        surprise = compute_surprise(
            actual=actual,
            forecast=forecast,
            previous=previous,
            event_name=primary.event_name,
            unit=unit,
        )

        best_impact = max(cluster, key=lambda e: impact_rank(e.impact))

        merged.append(
            MergedEvent(
                event_id=event_id,
                event_key=event_key,
                source=primary.source,
                sources=sources,
                event_name=primary.event_name,
                currency=primary.currency.upper(),
                release_time_utc=primary.release_time_utc,
                impact=best_impact.impact,
                impact_rank=impact_rank(best_impact.impact),
                actual=actual,
                forecast=forecast,
                previous=previous,
                surprise=surprise.value,
                surprise_pct=surprise.pct,
                polarity_signal=surprise.direction,
                status="released" if actual is not None else "upcoming",
                unit=unit,
                source_event_id=primary.source_event_id,
                raw_actual=raw_actual,
                raw_forecast=raw_forecast,
                raw_previous=raw_previous,
                members=list(cluster),
            )
        )

    merged.sort(key=lambda m: m.release_time_utc)
    return merged


def utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )
