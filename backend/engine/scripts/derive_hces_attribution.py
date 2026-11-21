"""Derive the household-spend attribution range from HCES 2023-24.

Why this exists: Layer B carries *household* essential spend but no household
composition. Charging 100% of it against one worker assumes a single earner;
charging 1/n assumes every member covers an equal share. Both are bounds, and
neither is known per worker. This script derives the lower bound from real
MoSPI data instead of guessing it.

Run: python scripts/derive_hces_attribution.py <hces_household_features.csv>
Writes: gigwala_engine/hces_attribution.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

SOURCE = "HCES 2023-24 household features (MoSPI), GigWala_HCES_Household_Features_2023_24.csv"
THIRTY_DAY = [
    "EXP_CONSUMER_SERVICES_EXCLUDING_CONVEYANCE_30DAYS",
    "EXP_CONVEYANCE_30DAYS",
    "EXP_ENTERTAINMENT_30DAYS",
    "EXP_HOUSEHOLD_CONSUMABLES_30DAYS",
    "EXP_MEDICAL_NON_HOSPITALISATION_30DAYS",
    "EXP_RENT_LODGING_30DAYS",
    "EXP_RENT_ACTUAL_30DAYS",
    "EXP_RENT_IMPUTED_30DAYS",
    "EXP_TOILET_ARTICLES_30DAYS",
]
ANNUAL = [
    "EXP_EDUCATION_365DAYS",
    "EXP_MEDICAL_HOSPITALISATION_365DAYS",
    "EXP_TAXES_AND_CESSES_365DAYS",
]


def derive(path: str | Path) -> dict:
    hh = pd.read_csv(path)
    missing = [c for c in ["HH_Size_FDQ", "Multiplier", *THIRTY_DAY, *ANNUAL] if c not in hh.columns]
    if missing:
        raise ValueError(f"HCES file is missing expected columns: {missing}")

    size = hh["HH_Size_FDQ"].replace(0, np.nan)
    monthly = hh[THIRTY_DAY].fillna(0).sum(axis=1) + hh[ANNUAL].fillna(0).sum(axis=1) / 12
    per_capita = monthly / size

    share = (1 / size).dropna()
    weights = hh.loc[share.index, "Multiplier"]

    return {
        "source": SOURCE,
        "method": (
            "Per-capita attribution = 1 / household size. Monthly household consumption = "
            "30-day items + (365-day items / 12). Weighted by the survey multiplier."
        ),
        "households": int(len(hh)),
        "median_household_size": float(size.median()),
        "mean_household_size": round(float(size.mean()), 3),
        "median_monthly_household_consumption_inr": round(float(monthly.median()), 2),
        "median_monthly_per_capita_consumption_inr": round(float(per_capita.median()), 2),
        "per_capita_attribution": {
            "median": round(float(share.median()), 4),
            "weighted_median": round(float(np.average(share, weights=weights)), 4),
            "mean": round(float(share.mean()), 4),
            "p10": round(float(share.quantile(0.10)), 4),
            "p90": round(float(share.quantile(0.90)), 4),
        },
        "bounds": {
            "sole_earner_upper_bound": 1.0,
            "per_capita_lower_bound": round(float(np.average(share, weights=weights)), 4),
            "note": (
                "The true per-worker share sits between these bounds and depends on how many "
                "household members earn. Layer B does not carry that, so the engine reports "
                "the band under both and defaults to the conservative (sole-earner) end."
            ),
        },
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    result = derive(sys.argv[1])
    out = Path(__file__).resolve().parents[1] / "gigwala_engine" / "hces_attribution.json"
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
