"""Order the framework catalogue so each dimension leads with its primary framework.

The order of the records in ``reference/frameworks/frameworks.json`` decides
which framework is quoted first for a dimension, so the primary framework of
each dimension is placed at the head of its group.

Run:
    & 'D:\\Economists Hub\\.venv\\Scripts\\python.exe' scripts/order_frameworks.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOGUE = ROOT / "reference" / "frameworks" / "frameworks.json"

#: The catalogue in reading order: the primary framework of each dimension
#: first, then the alternatives, then the cross-cutting frameworks.
ORDER = (
    # growth
    "ad_as",
    "growth_accounting",
    "potential_output",
    "aggregate_expenditures",
    # labor
    "labor_market_equilibrium",
    "phillips_curve",
    "demographic_supply",
    # inflation
    "demand_pull_supply_push",
    "money_and_prices",
    "inflation_measurement",
    # consumer
    "consumption_function",
    "marginal_utility",
    "behavioral_bias",
    # business
    "production_costs",
    "investment_demand",
    "supply_determinants",
    # monetary
    "money_market",
    "monetary_transmission",
    "financial_pricing",
    # fiscal and external
    "fiscal_policy",
    "open_economy",
    "public_finance",
    # stability
    "financial_instability",
    "business_cycle",
    "externalities_institutions",
    # cross-cutting
    "cycle_classification",
    "shocks_and_expectations",
    "usd_fundamentals",
    "long_run_development",
)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    catalogue = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    records = {record["id"]: record for record in catalogue["frameworks"]}
    missing = [identifier for identifier in ORDER if identifier not in records]
    extra = [identifier for identifier in records if identifier not in ORDER]
    if missing or extra:
        print(f"missing from the order: {missing}")
        print(f"not in the order: {extra}")
        return 1
    catalogue["frameworks"] = [records[identifier] for identifier in ORDER]
    CATALOGUE.write_text(
        json.dumps(catalogue, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"ordered {len(catalogue['frameworks'])} frameworks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
