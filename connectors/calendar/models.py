"""Calendar data model and value parsing helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

#: Impact labels used across providers.
IMPACT_RANK: dict[str, int] = {
    "high": 3,
    "medium": 2,
    "low": 1,
    "holiday": 0,
    "": 0,
}

_NUMBER_RE = re.compile(r"^\s*([+-]?[\d,]*\.?\d+)\s*([%A-Za-z]{0,4})\s*$")
_SEARCH_RE = re.compile(r"([+-]?\d[\d,]*(?:\.\d+)?)")

#: Multipliers used only for display (stored values keep the raw magnitude).
_SCALES = {"K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}


def impact_rank(impact: str | None) -> int:
    """Numeric rank for an impact label (High=3, Medium=2, Low=1)."""
    if not impact:
        return 0
    return IMPACT_RANK.get(impact.strip().lower(), 0)


def parse_value(raw: Any) -> tuple[float | None, str | None]:
    """Parse a provider value into ``(number, unit)``.

    Examples::

        "0.5%"  -> (0.5, "%")
        "1.2M"  -> (1.2, "M")
        "-145.7B" -> (-145.7, "B")
        "56.1" -> (56.1, None)
        ""     -> (None, None)

    Percentages stay in percentage points (0.5 means 0.5%) so that surprises
    are expressed in the natural unit of the indicator.
    """
    if raw is None:
        return None, None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw), None

    text = str(raw).strip()
    if not text or text.lower() in {"-", "n/a", "na", "none", "null", "?"}:
        return None, None

    cleaned = (
        text.replace("$", "")
        .replace("€", "")
        .replace("£", "")
        .replace("¥", "")
        .replace(" ", " ")
        .strip()
    )

    match = _NUMBER_RE.match(cleaned)
    if match:
        number = float(match.group(1).replace(",", ""))
        suffix = (match.group(2) or "").strip()
        unit = suffix or None
        if suffix.upper() in _SCALES:
            unit = suffix.upper()
        return number, unit

    search = _SEARCH_RE.search(cleaned)
    if not search:
        return None, None
    number = float(search.group(1).replace(",", ""))
    suffix = cleaned[search.end() :].strip()
    unit = suffix if suffix and len(suffix) <= 4 else None
    return number, unit


def to_utc_iso(value: Any) -> str | None:
    """Normalise a timestamp to ``YYYY-MM-DDTHH:MM:SSZ`` (UTC).

    Accepts ISO-8601 strings with or without offsets, ``datetime`` objects,
    and the ``YYYY-MM-DD HH:MM:SS`` shape used by investing.com.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        if not text:
            return None
        normalised = text.replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(normalised)
        except ValueError:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%d.%m.%Y %H:%M"):
                try:
                    dt = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
            else:
                return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (
        dt.astimezone(timezone.utc)
        .replace(microsecond=0, tzinfo=None)
        .isoformat()
        + "Z"
    )


@dataclass
class CalendarEvent:
    """A single economic-calendar release."""

    source: str
    event_name: str
    currency: str
    release_time_utc: str
    impact: str | None = None
    actual: float | None = None
    forecast: float | None = None
    previous: float | None = None
    raw_actual: str | None = None
    raw_forecast: str | None = None
    raw_previous: str | None = None
    unit: str | None = None
    source_event_id: str | None = None
    event_id: str | None = None
    event_key: str | None = None
    surprise: float | None = None
    surprise_pct: float | None = None
    polarity_signal: str | None = None
    status: str = "upcoming"
    merged_sources: list[str] = field(default_factory=list)
    #: True when the event was served from the bundled fixture instead of
    #: the live feed.
    from_fixture: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "event_name": self.event_name,
            "currency": self.currency,
            "release_time_utc": self.release_time_utc,
            "impact": self.impact,
            "impact_rank": impact_rank(self.impact),
            "actual": self.actual,
            "forecast": self.forecast,
            "previous": self.previous,
            "surprise": self.surprise,
            "surprise_pct": self.surprise_pct,
            "polarity_signal": self.polarity_signal,
            "status": self.status,
            "source_event_id": self.source_event_id,
            "event_id": self.event_id,
            "event_key": self.event_key,
            "unit": self.unit,
            "merged_sources": self.merged_sources or [self.source],
            "from_fixture": self.from_fixture,
            "raw_actual": self.raw_actual,
            "raw_forecast": self.raw_forecast,
            "raw_previous": self.raw_previous,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "CalendarEvent":
        return cls(
            source=payload.get("source", "unknown"),
            event_name=payload.get("event_name") or payload.get("name") or "",
            currency=(payload.get("currency") or "").upper(),
            release_time_utc=payload.get("release_time_utc") or "",
            impact=payload.get("impact"),
            actual=payload.get("actual"),
            forecast=payload.get("forecast"),
            previous=payload.get("previous"),
            raw_actual=payload.get("raw_actual"),
            raw_forecast=payload.get("raw_forecast"),
            raw_previous=payload.get("raw_previous"),
            unit=payload.get("unit"),
            source_event_id=payload.get("source_event_id"),
            event_id=payload.get("event_id"),
            event_key=payload.get("event_key"),
            surprise=payload.get("surprise"),
            surprise_pct=payload.get("surprise_pct"),
            polarity_signal=payload.get("polarity_signal"),
            status=payload.get("status", "upcoming"),
            merged_sources=list(payload.get("merged_sources") or []),
        )
