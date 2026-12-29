"""Print the annual regime panel as markdown.

    python scripts/annual_regime_report.py            # the table
    python scripts/annual_regime_report.py --markdown  # the whole section

Every number in the output is computed by ``analytics/annual_regime.py``
from the stored observations, so the report can never drift from the data.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analytics.annual_regime import (  # noqa: E402
    annual_panel,
    capital_validation,
    transmission_model,
)
from config import get_settings  # noqa: E402
from db.database import Database  # noqa: E402

COLUMNS = [
    ("year", "Year", 0),
    ("gdp_growth", "GDP %", 1),
    ("reference_growth", "Ref %", 1),
    ("output_gap", "Gap", 1),
    ("capital_growth", "K %", 1),
    ("labour_growth", "L %", 1),
    ("tfp_growth", "TFP %", 1),
    ("unemployment", "U %", 1),
    ("cpi_inflation", "CPI %", 1),
    ("core_inflation", "Core %", 1),
    ("policy_rate", "Fed %", 1),
    ("real_10y", "r10 %", 1),
    ("policy_gap", "Stance", 1),
    ("deficit_pct_gdp", "Def %", 1),
    ("debt_pct_gdp", "Debt %", 1),
    ("trade_balance", "Trade $m", 0),
    ("nfci", "NFCI", 2),
    ("dxy_mean", "DXY", 1),
    ("dxy_change", "DXY %", 1),
    ("gold_mean", "Gold", 0),
    ("gold_change", "Gold %", 1),
]


def _cell(value, digits: int) -> str:
    if value is None:
        return "—"
    if digits == 0:
        return f"{value:,.0f}"
    return f"{value:.{digits}f}"


def _cell_for(key: str, value, digits: int) -> str:
    if key == "year":
        return str(value)
    return _cell(value, digits)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="annual_regime_report")
    parser.add_argument("--markdown", action="store_true", help="print the whole section")
    args = parser.parse_args(argv)

    settings = get_settings()
    db = Database(settings.db_path)
    model = transmission_model(db)
    panel = annual_panel(db, settings, model=model)

    header = "| " + " | ".join(label for _, label, _ in COLUMNS) + " |"
    divider = "|" + "|".join(["---"] * len(COLUMNS)) + "|"
    print(header)
    print(divider)
    for entry in panel:
        metrics = entry["metrics"]
        cells = [_cell_for(key, metrics.get(key), digits) for key, _, digits in COLUMNS]
        print("| " + " | ".join(cells) + " |")

    print()
    print("| Year | Regime | Policy | Driver | USD score | USD label | Gold bias |")
    print("|---|---|---|---|---|---|---|")
    for entry in panel:
        print(
            "| {year} | {regime} | {policy} | {driver} | {score:+.1f} | {label} | {gold} |".format(
                year=entry["year"],
                regime=entry["regime"],
                policy=entry["policy_state"]["state"],
                driver=entry["driver"],
                score=entry["usd"]["score"],
                label=entry["usd"]["label"],
                gold=entry["gold"]["bias"],
            )
        )

    print()
    print("| Year | DXY realised | DXY macro | DXY residual | Gold realised | Gold macro | Gold residual |")
    print("|---|---|---|---|---|---|---|")
    for entry in panel:
        predicted = entry.get("predicted") or {}
        dollar = predicted.get("dollar") or {}
        gold = predicted.get("gold") or {}
        print(
            "| {year} | {dr} | {dm} | {dx} | {gr} | {gm} | {gx} |".format(
                year=entry["year"],
                dr=_cell(dollar.get("realised_pct"), 1),
                dm=_cell(dollar.get("macro_pct"), 1),
                dx=_cell(dollar.get("residual_pct"), 1),
                gr=_cell(gold.get("realised_pct"), 1),
                gm=_cell(gold.get("macro_pct"), 1),
                gx=_cell(gold.get("residual_pct"), 1),
            )
        )

    print()
    print("## The fitted models")
    for key in ("dollar", "gold"):
        fit = model[key]
        print(f"\n**{key}** - n={fit.get('n')}, R²={fit.get('r2')}")
        for term, coef, se, t in zip(
            fit.get("terms", []),
            fit.get("coefficients", []),
            fit.get("std_errors", []),
            fit.get("t_stats", []),
        ):
            print(f"  {term:<16} {coef:+.5f}   se {se:.5f}   t {t:+.2f}")

    print()
    for sub in model["sub_periods"]:
        print(f"\n**{sub['label']}** - n={sub['observations']}")
        for key in ("dollar", "gold"):
            fit = sub[key]
            print(f"  {key}: R²={fit.get('r2')}")
            for term, coef, se, t in zip(
                fit.get("terms", []),
                fit.get("coefficients", []),
                fit.get("std_errors", []),
                fit.get("t_stats", []),
            ):
                print(f"    {term:<16} {coef:+.5f}   se {se:.5f}   t {t:+.2f}")

    print()
    print("Capital stock validation:", capital_validation(db))
    db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
