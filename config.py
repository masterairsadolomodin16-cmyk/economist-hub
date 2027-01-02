"""Central configuration for the Economist Hub.

Every tunable lives here so the connectors, the sync pipeline and the dashboard
read from a single source of truth.  Values are resolved from the environment
(``.env`` is loaded automatically) with safe defaults so the project runs
out-of-the-box against the bundled fixtures.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

try:  # python-dotenv is a hard dependency, but never crash if it is missing.
    from dotenv import load_dotenv
except Exception:  # pragma: no cover - defensive only

    def load_dotenv(*_args: Any, **_kwargs: Any) -> bool:  # type: ignore[misc]
        return False


ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
load_dotenv()


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return default
    value = value.strip()
    return value if value else default


def _env_bool(name: str, default: bool = False) -> bool:
    raw = _env(name)
    if raw is None:
        return default
    return raw.lower() in {"1", "true", "yes", "on", "y"}


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def _env_list(name: str, default: list[str] | None = None) -> list[str]:
    raw = _env(name)
    if raw is None:
        return list(default or [])
    return [item.strip() for item in raw.split(",") if item.strip()]


def _env_kv_int(name: str, default: dict[str, int]) -> dict[str, int]:
    """Parse a ``key=value,key=value`` environment variable into an int map.

    The parsed keys are **merged** over the defaults, not substituted for
    them: a setting that names one frequency must not silently drop the
    threshold of every other frequency and turn the staleness engine off.
    """
    raw = _env(name)
    if raw is None:
        return dict(default)
    parsed: dict[str, int] = {}
    for pair in raw.split(","):
        key, sep, value = pair.partition("=")
        key = key.strip().lower()
        if not sep or not key:
            continue
        try:
            parsed[key] = int(float(value.strip()))
        except (TypeError, ValueError):
            continue
    merged = dict(default)
    merged.update(parsed)
    return merged


def _resolve_path(value: str | None, default: Path) -> Path:
    path = Path(value) if value else default
    if not path.is_absolute():
        path = ROOT / path
    return path


#: FRED series tracked by the hub (official macro layer).
DEFAULT_FRED_SERIES: list[str] = [
    "M2SL",  # US Money Supply (M2)
    "FEDFUNDS",  # Effective Federal Funds Rate
    "DFF",  # Federal Funds Rate (daily)
    "UNRATE",  # Unemployment Rate
    "CPIAUCSL",  # CPI All Urban Consumers
    "PCEPILFE",  # Core PCE Price Index
    "PCEC96",  # Real Personal Consumption Expenditures
    "GDPC1",  # Real Gross Domestic Product
    "GCEC1",  # Real Government Consumption Expenditures
    "NETEXC",  # Net Exports of Goods and Services
    "RBUSBIS",  # Real Broad Dollar Index
    "DTWEXBGS",  # Nominal Broad Dollar Index
    "DGS2",  # 2-Year Treasury Constant Maturity Rate
    "DGS10",  # 10-Year Treasury Constant Maturity Rate
]

#: Economic / financial intelligence series added on top of the macro layer.
#:
#: Every id below was verified against the official FRED catalog
#: (``scripts/verify_series.py``).  The ISM PMI is **not** in this list: the
#: manufacturing / services PMI is consumed through the economic calendar,
#: never through a synthetic FRED proxy.
ECONOMIC_SERIES: list[str] = [
    # ---- inflation ------------------------------------------------------
    "CPILFESL",  # CPI, all items less food and energy
    "PCEPI",  # PCE price index
    "PPIACO",  # PPI, all commodities
    # ---- consumer --------------------------------------------------------
    "PSAVERT",  # personal saving rate
    "UMCSENT",  # University of Michigan consumer sentiment
    "RSXFS",  # advance retail sales
    # ---- business activity ----------------------------------------------
    "INDPRO",  # industrial production
    "TCU",  # capacity utilisation
    "DGORDER",  # durable goods new orders
    "AMTMNO",  # total manufacturing new orders
    "NEWORDER",  # nondefense capital goods orders ex aircraft
    "MANEMP",  # manufacturing employment
    # ---- fiscal & trade --------------------------------------------------
    "BOPGSTB",  # trade balance (goods and services)
    "MTSDS133FMS",  # federal surplus or deficit
    "GFDEBTN",  # total public debt
    "GDP",  # nominal gross domestic product
    "FYFSGDA188S",  # federal surplus or deficit, percent of GDP
    "GPDIC1",  # real gross private domestic investment
    "RKNANPUSA666NRUG",  # capital stock (Penn World Table, constant national prices)
    # ---- rates, curve, financial stability -------------------------------
    "T10Y2Y",  # 10y minus 2y Treasury curve
    "T10YIE",  # 10y breakeven inflation rate
    "DFII10",  # 10y TIPS real yield
    "NFCI",  # Chicago Fed national financial conditions index
    "STLFSI4",  # St. Louis Fed financial stress index
    "BAMLH0A0HYM2",  # ICE BofA US high yield option-adjusted spread
    "DPRIME",  # bank prime loan rate
    # ---- labour & credit -------------------------------------------------
    "PAYEMS",  # total non-farm payroll employment
    "ICSA",  # initial jobless claims
    "REVOLSL",  # revolving consumer credit
    "CCLACBW027SBOG",  # credit card loans, all commercial banks
    "DRCCLACBS",  # credit card delinquency rate
    "TDSP",  # household debt service ratio
    # ---- income -----------------------------------------------------------
    "DSPIC96",  # real disposable personal income
    "A191RL1Q225SBEA",  # real GDP, percent change from preceding period
]

#: Staleness thresholds in days, keyed by observation frequency.
#:
#: A series whose newest observation is older than its threshold is reported as
#: ``DELAYED``; beyond twice the threshold it is ``STALE``.
#:
#: The thresholds follow the publication schedule of the frequency, not a
#: round number:
#:
#: * ``daily`` - five days covers a weekend plus a holiday or two;
#: * ``weekly`` - ten days covers one missed week;
#: * ``monthly`` - a month is 28 to 31 days, so a healthy series is up to
#:   three prints behind before it counts as delayed;
#: * ``quarterly`` - two quarters are 183 days, and a quarterly series that
#:   publishes with a lag sits at roughly 185 days, so the threshold has to
#:   clear that before the engine calls it delayed;
#: * ``annual`` - an annual print can be a year and a half old before the
#:   next one is due.
#:
#: A frequency without a threshold is reported as *no threshold configured*
#: rather than being judged - the engine never guesses.
DEFAULT_DATA_STALENESS_DAYS: dict[str, int] = {
    "daily": 5,
    "weekly": 10,
    "monthly": 100,
    "quarterly": 235,
    "annual": 400,
}

#: Series whose publication cadence differs from the label FRED carries.
#:
#: FRED dates the observations of the H.10 exchange rates and of the prime
#: loan rate daily but *publishes* them weekly.  Judged against a daily
#: threshold, a series that is exactly on schedule reads as delayed - the
#: engine cries wolf.  The override states the real release cadence.
#:
#: ``RBUSBIS`` is left alone: FRED labels it monthly and the release it
#: belongs to is weekly, but the series as published is on a monthly cadence
#: and stays inside the monthly threshold.
PUBLICATION_CADENCE_OVERRIDES: dict[str, str] = {
    "DTWEXBGS": "weekly",  # Nominal Broad Dollar Index - H.10, released weekly
    "DPRIME": "weekly",  # Bank Prime Loan Rate - released weekly
}

#: FRED series the hub must never track.
#:
#: ``NAPMN`` / ``NAPM`` / ``NAPMNO`` are not ISM indicators and ``ISRATIO`` is
#: not a valid ISM series either - the ISM PMI is read from the economic
#: calendar instead.  They are listed here so a future change never
#: re-introduces them.
INVALID_ISM_SERIES: tuple[str, ...] = ("NAPMN", "NAPM", "NAPMNO", "ISRATIO")

#: Human readable labels for the dashboard.
FRED_LABELS: dict[str, str] = {
    "M2SL": "M2 Money Supply",
    "FEDFUNDS": "Effective Fed Funds",
    "DFF": "Fed Funds Rate (daily)",
    "UNRATE": "Unemployment Rate",
    "CPIAUCSL": "CPI (All Urban)",
    "PCEPILFE": "Core PCE Price Index",
    "PCEC96": "Real Consumer Spending",
    "GDPC1": "Real GDP",
    "GCEC1": "Real Gov't Consumption",
    "NETEXC": "Net Exports",
    "RBUSBIS": "Real Broad Dollar",
    "DTWEXBGS": "Nominal Broad Dollar",
    "DGS2": "2Y Treasury",
    "DGS10": "10Y Treasury",
    # ---- economic / financial intelligence layer ------------------------
    "CPILFESL": "Core CPI",
    "PCEPI": "PCE Price Index",
    "PPIACO": "PPI All Commodities",
    "PSAVERT": "Personal Saving Rate",
    "UMCSENT": "UMich Consumer Sentiment",
    "RSXFS": "Advance Retail Sales",
    "INDPRO": "Industrial Production",
    "TCU": "Capacity Utilization",
    "DGORDER": "Durable Goods Orders",
    "AMTMNO": "Total Mfg New Orders",
    "NEWORDER": "Core Capital Goods Orders",
    "MANEMP": "Manufacturing Employment",
    "BOPGSTB": "Trade Balance",
    "MTSDS133FMS": "Federal Surplus/Deficit",
    "GFDEBTN": "Total Public Debt",
    "GDP": "Nominal GDP",
    "FYFSGDA188S": "Deficit % of GDP",
    "GPDIC1": "Real Private Investment",
    "RKNANPUSA666NRUG": "Capital Stock (PWT)",
    "T10Y2Y": "10Y-2Y Curve",
    "T10YIE": "10Y Breakeven Inflation",
    "DFII10": "10Y TIPS Real Yield",
    "NFCI": "Chicago Fed NFCI",
    "STLFSI4": "St. Louis Fed Stress Index",
    "BAMLH0A0HYM2": "US High Yield OAS",
    "DPRIME": "Bank Prime Loan Rate",
    "PAYEMS": "Non-Farm Payrolls",
    "ICSA": "Initial Jobless Claims",
    "REVOLSL": "Revolving Consumer Credit",
    "CCLACBW027SBOG": "Credit Card Loans",
    "DRCCLACBS": "Credit Card Delinquency Rate",
    "TDSP": "Household Debt Service Ratio",
    "DSPIC96": "Real Disposable Income",
    "A191RL1Q225SBEA": "Real GDP % Change",
}

#: Units per FRED series, used for formatting on the dashboard.
FRED_UNITS: dict[str, str] = {
    "M2SL": "USD bn",
    "FEDFUNDS": "%",
    "DFF": "%",
    "UNRATE": "%",
    "CPIAUCSL": "index",
    "PCEPILFE": "index",
    "PCEC96": "chained 2017 USD",
    "GDPC1": "chained 2017 USD",
    "GCEC1": "chained 2017 USD",
    "NETEXC": "USD bn",
    "RBUSBIS": "index",
    "DTWEXBGS": "index",
    "DGS2": "%",
    "DGS10": "%",
    # ---- economic / financial intelligence layer ------------------------
    "CPILFESL": "index",
    "PCEPI": "index",
    "PPIACO": "index",
    "PSAVERT": "%",
    "UMCSENT": "index",
    "RSXFS": "USD mn",
    "INDPRO": "index",
    "TCU": "%",
    "DGORDER": "USD mn",
    "AMTMNO": "USD mn",
    "NEWORDER": "USD mn",
    "MANEMP": "thousands",
    "BOPGSTB": "USD mn",
    "MTSDS133FMS": "USD mn",
    "GFDEBTN": "USD mn",
    "GDP": "USD bn",
    "FYFSGDA188S": "% of GDP",
    "GPDIC1": "chained 2017 USD",
    "RKNANPUSA666NRUG": "constant national prices",
    "T10Y2Y": "%",
    "T10YIE": "%",
    "DFII10": "%",
    "NFCI": "index",
    "STLFSI4": "index",
    "BAMLH0A0HYM2": "%",
    "DPRIME": "%",
    "PAYEMS": "thousands",
    "ICSA": "thousands",
    "REVOLSL": "USD mn",
    "CCLACBW027SBOG": "USD bn",
    "DRCCLACBS": "%",
    "TDSP": "%",
    "DSPIC96": "chained 2017 USD",
    "A191RL1Q225SBEA": "% q/q",
}

#: Categories used by the indicator registry and the data-quality report.
INDICATOR_CATEGORIES: tuple[str, ...] = (
    "growth",
    "labor",
    "inflation",
    "consumer",
    "business",
    "monetary",
    "fiscal_trade",
    "stability",
)

#: Polarity vocabulary - identical to ``connectors.calendar.surprise``:
#: ``higher_hawkish`` (a higher print is bullish for the USD),
#: ``higher_dovish`` (a higher print is bearish for the USD) and ``neutral``.
POLARITY_HIGHER_HAWKISH = "higher_hawkish"
POLARITY_HIGHER_DOVISH = "higher_dovish"
POLARITY_NEUTRAL = "neutral"


def _registry_entry(
    category: str,
    polarity: str,
    note: str = "",
    tier: str = "official",
) -> dict[str, str]:
    return {"tier": tier, "category": category, "polarity": polarity, "note": note}


#: Registry describing every tracked indicator: tier, category, polarity and a
#: human readable note.  The sync pipeline persists this into the
#: ``indicator_meta`` table so the dashboard can explain *what* a series is
#: instead of showing a bare id.
INDICATOR_REGISTRY: dict[str, dict[str, str]] = {
    # ---- original macro layer --------------------------------------------
    "M2SL": _registry_entry("monetary", POLARITY_HIGHER_HAWKISH, "broad money - liquidity proxy"),
    "FEDFUNDS": _registry_entry("monetary", POLARITY_HIGHER_HAWKISH, "policy rate"),
    "DFF": _registry_entry("monetary", POLARITY_HIGHER_HAWKISH, "policy rate, daily"),
    "UNRATE": _registry_entry("labor", POLARITY_HIGHER_DOVISH, "labour market slack"),
    "CPIAUCSL": _registry_entry("inflation", POLARITY_HIGHER_HAWKISH, "headline CPI"),
    "PCEPILFE": _registry_entry("inflation", POLARITY_HIGHER_HAWKISH, "core PCE"),
    "PCEC96": _registry_entry("growth", POLARITY_HIGHER_HAWKISH, "real consumer spending"),
    "GDPC1": _registry_entry("growth", POLARITY_HIGHER_HAWKISH, "real GDP"),
    "GCEC1": _registry_entry("growth", POLARITY_HIGHER_HAWKISH, "real government spending"),
    "NETEXC": _registry_entry("fiscal_trade", POLARITY_NEUTRAL, "real net exports"),
    "RBUSBIS": _registry_entry("monetary", POLARITY_HIGHER_HAWKISH, "broad dollar - stronger USD"),
    "DTWEXBGS": _registry_entry("monetary", POLARITY_HIGHER_HAWKISH, "nominal broad dollar"),
    "DGS2": _registry_entry("monetary", POLARITY_HIGHER_HAWKISH, "2y Treasury yield"),
    "DGS10": _registry_entry("monetary", POLARITY_HIGHER_HAWKISH, "10y Treasury yield"),
    # ---- economic / financial intelligence layer ------------------------
    "CPILFESL": _registry_entry("inflation", POLARITY_HIGHER_HAWKISH, "core CPI"),
    "PCEPI": _registry_entry("inflation", POLARITY_HIGHER_HAWKISH, "headline PCE price index"),
    "PPIACO": _registry_entry("inflation", POLARITY_HIGHER_HAWKISH, "producer prices"),
    "PSAVERT": _registry_entry("consumer", POLARITY_HIGHER_DOVISH, "household saving - weak demand"),
    "UMCSENT": _registry_entry("consumer", POLARITY_HIGHER_DOVISH, "consumer sentiment"),
    "RSXFS": _registry_entry("consumer", POLARITY_HIGHER_HAWKISH, "retail demand"),
    "INDPRO": _registry_entry("business", POLARITY_HIGHER_HAWKISH, "industrial output"),
    "TCU": _registry_entry("business", POLARITY_HIGHER_HAWKISH, "capacity utilisation"),
    "DGORDER": _registry_entry("business", POLARITY_HIGHER_HAWKISH, "durable goods orders"),
    "AMTMNO": _registry_entry("business", POLARITY_HIGHER_HAWKISH, "total manufacturing orders"),
    "NEWORDER": _registry_entry("business", POLARITY_HIGHER_HAWKISH, "core capital goods orders"),
    "MANEMP": _registry_entry("labor", POLARITY_HIGHER_HAWKISH, "factory employment"),
    "BOPGSTB": _registry_entry("fiscal_trade", POLARITY_NEUTRAL, "trade balance"),
    "MTSDS133FMS": _registry_entry("fiscal_trade", POLARITY_NEUTRAL, "federal surplus or deficit"),
    "GFDEBTN": _registry_entry("fiscal_trade", POLARITY_NEUTRAL, "total public debt"),
    "T10Y2Y": _registry_entry("monetary", POLARITY_NEUTRAL, "curve slope - regime dependent"),
    "T10YIE": _registry_entry("inflation", POLARITY_HIGHER_HAWKISH, "market inflation expectations"),
    "DFII10": _registry_entry("monetary", POLARITY_HIGHER_HAWKISH, "real policy rate"),
    "NFCI": _registry_entry("stability", POLARITY_HIGHER_HAWKISH, "positive = tighter than average"),
    "STLFSI4": _registry_entry("stability", POLARITY_HIGHER_HAWKISH, "stress supports the safe-haven USD"),
    "BAMLH0A0HYM2": _registry_entry("stability", POLARITY_HIGHER_HAWKISH, "credit stress supports the USD"),
    "DPRIME": _registry_entry("monetary", POLARITY_HIGHER_HAWKISH, "bank lending rate"),
    "PAYEMS": _registry_entry("labor", POLARITY_HIGHER_HAWKISH, "total non-farm payroll employment"),
    "ICSA": _registry_entry("labor", POLARITY_HIGHER_DOVISH, "jobless claims - labour slack"),
    "REVOLSL": _registry_entry("consumer", POLARITY_NEUTRAL, "revolving credit outstanding"),
    "CCLACBW027SBOG": _registry_entry("consumer", POLARITY_NEUTRAL, "credit card balances"),
    "DRCCLACBS": _registry_entry("stability", POLARITY_HIGHER_HAWKISH, "credit stress supports the USD"),
    "TDSP": _registry_entry("consumer", POLARITY_HIGHER_DOVISH, "household debt service - squeezed consumer"),
    "DSPIC96": _registry_entry("consumer", POLARITY_HIGHER_HAWKISH, "real disposable income"),
    "A191RL1Q225SBEA": _registry_entry("growth", POLARITY_HIGHER_HAWKISH, "real GDP growth rate"),
}

#: Events that always trigger an alert when they print an actual value.
DEFAULT_HIGH_IMPACT_KEYWORDS: list[str] = [
    "CPI",
    "NFP",
    "Non-Farm",
    "Nonfarm",
    "FOMC",
    "GDP",
    "PCE",
    "Retail Sales",
    "ISM",
    "Claims",
    "Unemployment",
    "Payroll",
    "Wages",
    "PMI",
]


@dataclass(frozen=True)
class Settings:
    """Resolved runtime configuration."""

    root: Path = ROOT
    db_path: Path = ROOT / "data" / "economist_hub.db"
    curated_dir: Path = ROOT / "data" / "curated"
    fixtures_dir: Path = ROOT / "data" / "fixtures"

    fred_api_key: str | None = None
    fred_base_url: str = "https://api.stlouisfed.org/fred"
    fred_series: list[str] = field(default_factory=lambda: list(DEFAULT_FRED_SERIES))

    # --- economic intelligence layer --------------------------------------
    #: The original macro layer (kept separate from ``fred_series`` so the
    #: existing dashboard / regime engine keep their original scope).
    fred_macro_series: list[str] = field(default_factory=lambda: list(DEFAULT_FRED_SERIES))
    #: The additional economic / financial intelligence series.
    fred_economic_series: list[str] = field(default_factory=lambda: list(ECONOMIC_SERIES))
    #: When ``False`` only the last ``fred_history_lookback_days`` of
    #: observations are pulled (FRED ``observation_start``).  A full audit of
    #: old revisions needs ``True``.
    fred_full_history: bool = False
    fred_history_lookback_days: int = 120
    #: The window the *fast* refresh uses: a short pull that finds every new
    #: print and every recent revision without re-downloading the history.
    #: This is what the scheduled refresh runs on, several times an hour.
    fred_fast_lookback_days: int = 30
    #: Staleness thresholds (days) per observation frequency.
    data_staleness_days: dict[str, int] = field(
        default_factory=lambda: dict(DEFAULT_DATA_STALENESS_DAYS)
    )

    http_timeout: float = 30.0
    http_retries: int = 3
    user_agent: str = (
        "EconomistHub/1.0 (+https://github.com/; macro fundamentals bot)"
    )

    ff_feed_urls: list[str] = field(
        default_factory=lambda: [
            "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
            "https://nfs.faireconomy.media/ff_calendar_nextweek.json",
        ]
    )
    investing_api_url: str | None = None
    apify_token: str | None = None
    investing_apify_actor: str | None = None
    investing_scrape_enabled: bool = True

    market_provider: str = "yahoo"
    dxy_symbol: str = "DX-Y.NYB"
    uup_symbol: str = "UUP"
    eurusd_symbol: str = "EURUSD=X"
    ust2y_symbol: str = "2YY=F"
    ust10y_symbol: str = "^TNX"
    usdjpy_symbol: str = "JPY=X"
    gbpusd_symbol: str = "GBPUSD=X"
    xauusd_symbol: str = "GC=F"

    webhook_url: str | None = None
    #: The economic bot's own webhook.  When it is set the bot posts there
    #: instead of the release alerts' endpoint, so the two voices can be
    #: separated without a second configuration.
    discord_webhook_url: str | None = None
    webhook_timeout: float = 10.0
    #: Schemes a webhook URL may use (``https`` by default, ``http`` allowed
    #: for self-hosted receivers).
    webhook_allowed_schemes: list[str] = field(
        default_factory=lambda: ["https", "http"]
    )

    currency: str = "USD"
    dedupe_tolerance_minutes: int = 90
    high_impact_keywords: list[str] = field(
        default_factory=lambda: list(DEFAULT_HIGH_IMPACT_KEYWORDS)
    )
    sync_lookback_days: int = 14
    calendar_poll_seconds: int = 60
    export_parquet: bool = True
    regime_lookback: int = 60
    hawkish_threshold: float = 60.0
    dovish_threshold: float = 40.0
    offline: bool = False

    # ------------------------------------------------------------------
    @classmethod
    def from_env(cls) -> "Settings":
        """Build a :class:`Settings` instance from the process environment."""

        fred_series = _env_list("FRED_SERIES", DEFAULT_FRED_SERIES)
        macro_series = _env_list("FRED_MACRO_SERIES", DEFAULT_FRED_SERIES)
        economic_series = _env_list("FRED_ECONOMIC_SERIES", ECONOMIC_SERIES)
        ff_feeds = _env_list("FF_FEED_URLS", None) or [
            "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
            "https://nfs.faireconomy.media/ff_calendar_nextweek.json",
        ]
        keywords = _env_list("HIGH_IMPACT_KEYWORDS", DEFAULT_HIGH_IMPACT_KEYWORDS)
        return cls(
            db_path=_resolve_path(_env("DB_PATH"), ROOT / "data" / "economist_hub.db"),
            curated_dir=_resolve_path(_env("CURATED_DIR"), ROOT / "data" / "curated"),
            fixtures_dir=_resolve_path(_env("FIXTURES_DIR"), ROOT / "data" / "fixtures"),
            fred_api_key=_env("FRED_API_KEY"),
            fred_base_url=_env("FRED_BASE_URL", "https://api.stlouisfed.org/fred") or "",
            fred_series=fred_series,
            fred_macro_series=macro_series,
            fred_economic_series=economic_series,
            fred_full_history=_env_bool("FRED_FULL_HISTORY", False),
            fred_history_lookback_days=_env_int("FRED_HISTORY_LOOKBACK_DAYS", 120),
            fred_fast_lookback_days=_env_int("FRED_FAST_LOOKBACK_DAYS", 30),
            data_staleness_days=_env_kv_int(
                "DATA_STALENESS_DAYS", DEFAULT_DATA_STALENESS_DAYS
            ),
            http_timeout=_env_float("HTTP_TIMEOUT", 30.0),
            http_retries=_env_int("HTTP_RETRIES", 3),
            ff_feed_urls=ff_feeds,
            investing_api_url=_env("INVESTING_API_URL"),
            apify_token=_env("APIFY_TOKEN"),
            investing_apify_actor=_env("INVESTING_APIFY_ACTOR"),
            investing_scrape_enabled=_env_bool("INVESTING_SCRAPE_ENABLED", True),
            market_provider=_env("MARKET_PROVIDER", "yahoo") or "yahoo",
            dxy_symbol=_env("DXY_SYMBOL", "DX-Y.NYB") or "DX-Y.NYB",
            uup_symbol=_env("UUP_SYMBOL", "UUP") or "UUP",
            eurusd_symbol=_env("EURUSD_SYMBOL", "EURUSD=X") or "EURUSD=X",
            ust2y_symbol=_env("UST2Y_SYMBOL", "2YY=F") or "2YY=F",
            ust10y_symbol=_env("UST10Y_SYMBOL", "^TNX") or "^TNX",
            usdjpy_symbol=_env("USDJPY_SYMBOL", "JPY=X") or "JPY=X",
            gbpusd_symbol=_env("GBPUSD_SYMBOL", "GBPUSD=X") or "GBPUSD=X",
            xauusd_symbol=_env("XAUUSD_SYMBOL", "GC=F") or "GC=F",
            webhook_url=_env("WEBHOOK_URL"),
            discord_webhook_url=_env("DISCORD_WEBHOOK_URL"),
            webhook_timeout=_env_float("WEBHOOK_TIMEOUT", 10.0),
            webhook_allowed_schemes=_env_list(
                "WEBHOOK_ALLOWED_SCHEMES", ["https", "http"]
            ),
            currency=_env("TARGET_CURRENCY", "USD") or "USD",
            dedupe_tolerance_minutes=_env_int("DEDUPE_TOLERANCE_MINUTES", 90),
            high_impact_keywords=keywords,
            sync_lookback_days=_env_int("SYNC_LOOKBACK_DAYS", 14),
            calendar_poll_seconds=_env_int("CALENDAR_POLL_SECONDS", 60),
            export_parquet=_env_bool("EXPORT_PARQUET", True),
            regime_lookback=_env_int("REGIME_LOOKBACK", 60),
            hawkish_threshold=_env_float("HAWKISH_THRESHOLD", 60.0),
            dovish_threshold=_env_float("DOVISH_THRESHOLD", 40.0),
            offline=_env_bool("OFFLINE_MODE", False),
        )

    # ------------------------------------------------------------------
    @property
    def fred_configured(self) -> bool:
        return bool(self.fred_api_key)

    @property
    def fred_series_meta(self) -> dict[str, dict[str, str]]:
        return {
            sid: {
                "label": FRED_LABELS.get(sid, sid),
                "unit": FRED_UNITS.get(sid, ""),
            }
            for sid in self.fred_series
        }

    @property
    def fred_all_series(self) -> list[str]:
        """Macro layer + economic intelligence layer, de-duplicated, in order.

        This is the list the ``--mode macro`` sync pulls: the original macro
        series first, then the economic series.  Duplicates (a series listed in
        both groups) are kept only once.
        """
        seen: set[str] = set()
        ordered: list[str] = []
        for series_id in list(self.fred_macro_series) + list(self.fred_economic_series):
            if series_id and series_id not in seen:
                seen.add(series_id)
                ordered.append(series_id)
        return ordered

    def ensure_dirs(self) -> None:
        """Create the directories the hub writes to."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.curated_dir.mkdir(parents=True, exist_ok=True)
        (self.fixtures_dir / "calendar").mkdir(parents=True, exist_ok=True)
        (self.fixtures_dir / "fred").mkdir(parents=True, exist_ok=True)
        (self.fixtures_dir / "market").mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings (cached)."""
    return Settings.from_env()


def reset_settings_cache() -> None:
    """Drop the cached settings - used by the test-suite."""
    get_settings.cache_clear()
