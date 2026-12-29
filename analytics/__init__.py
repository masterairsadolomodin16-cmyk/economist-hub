"""Analytics layer: economic condition, USD regime and cross-asset intelligence.

Every module here reads the stored database and never the network, so the
whole analytical layer can be exercised offline and deterministically.
"""

from .cross_asset import (  # noqa: F401
    CrossAssetReport,
    analyze_cross_asset,
)
from .data_quality import (  # noqa: F401
    DataQualityReport,
    SeriesHealth,
    assess_data_quality,
    classify_tier,
    validate_series_metadata,
)
from .economic_condition import (  # noqa: F401
    CONDITION_KEYS,
    DIMENSION_KEYS,
    DIMENSION_WEIGHTS,
    EconomyAssessment,
    EconomyConditionEngine,
    analyze_economy,
    compute_score_bands,
    run_assessment,
)
from .usd_regime import (  # noqa: F401
    BIAS_DOVISH,
    BIAS_HAWKISH,
    BIAS_NEUTRAL,
    PILLAR_KEYS,
    PILLAR_LABELS,
    PILLAR_WEIGHTS,
    Pillar,
    RegimeReport,
    Signal,
    UsdRegimeEngine,
    compute_regime,
)

__all__ = [
    "BIAS_DOVISH",
    "BIAS_HAWKISH",
    "BIAS_NEUTRAL",
    "CONDITION_KEYS",
    "CrossAssetReport",
    "DIMENSION_KEYS",
    "DIMENSION_WEIGHTS",
    "DataQualityReport",
    "EconomyAssessment",
    "EconomyConditionEngine",
    "PILLAR_KEYS",
    "PILLAR_LABELS",
    "PILLAR_WEIGHTS",
    "Pillar",
    "RegimeReport",
    "SeriesHealth",
    "Signal",
    "UsdRegimeEngine",
    "analyze_cross_asset",
    "analyze_economy",
    "assess_data_quality",
    "classify_tier",
    "compute_regime",
    "compute_score_bands",
    "run_assessment",
    "validate_series_metadata",
]
