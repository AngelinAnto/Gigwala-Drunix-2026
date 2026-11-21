"""Indian-economy stress scenarios and archetype test cases.

Run: python scripts/stress_test.py [--limit N]
Writes out/ml/stress_report.json and prints a table.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gigwala_engine.engine import assess  # noqa: E402
from gigwala_engine.ingest import load_csv  # noqa: E402
from gigwala_engine.policy import DEFAULT_POLICY  # noqa: E402

from gigwala_ml.population import ARCHETYPES, from_archetype, parameter_table  # noqa: E402
from gigwala_ml.stress import run  # noqa: E402

SALT = (ROOT / "data" / ".salt").read_text().strip() if (ROOT / "data" / ".salt").exists() else "stress-salt"
OUT = ROOT / "out" / "ml"

ap = argparse.ArgumentParser()
ap.add_argument("--limit", type=int, default=300)
args = ap.parse_args()

records = list(load_csv(ROOT / "data" / "layer_b_unlabeled_1000.csv"))

print("=" * 96)
print(f"  STRESS SCENARIOS  ({min(args.limit, len(records))} workers per scenario)")
print("=" * 96)
print(f"  {'scenario':<34}{'band':>7}{'grade':>7}{'route':>7}{'review':>8}   {'mean GAI':<16}")
print("  " + "-" * 92)

results = run(records, DEFAULT_POLICY, SALT, limit=args.limit)
for r in results:
    gai = f"{r.mean_gai_before} -> {r.mean_gai_after}"
    print(f"  {r.label:<34}{r.band_changes:>7}{r.grade_changes:>7}"
          f"{r.routing_changes:>7}{r.to_review:>8}   {gai:<16}")

print()
print("  Every multiplier above is an ASSUMPTION. The observed 90-day window shows no")
print("  festival effect (peak week 1.08x median), so none of these are measured.")
print()

print("=" * 96)
print("  ARCHETYPE TEST CASES (illustrative composites, not statistics)")
print("=" * 96)
print(f"  {'archetype':<32}{'income':>10}{'loan':>9}{'band':>20}{'grade':>8}{'GAI':>7}")
print("  " + "-" * 92)
template = records[0]
archetype_rows = []
for a in ARCHETYPES:
    rec = from_archetype(template, a)
    result = assess(rec, DEFAULT_POLICY, salt=SALT)
    gai = f"{result.gai:.1f}" if result.gai is not None else "none"
    print(f"  {a.label:<32}{a.income_30d_inr:>10,.0f}{a.loan_inr:>9,.0f}"
          f"{result.capacity_band:>20}{result.evidence_grade:>8}{gai:>7}")
    archetype_rows.append({
        "key": a.key, "label": a.label, "source": a.source,
        "income_30d_inr": a.income_30d_inr, "loan_inr": a.loan_inr,
        "tenure_days": a.tenure_days,
        "capacity_band": result.capacity_band,
        "capacity_band_per_capita": result.capacity_band_per_capita,
        "evidence_grade": result.evidence_grade,
        "routing": result.routing,
        "gai": result.gai,
        "reason_codes": [r.code for r in result.reason_codes],
    })

print()
print("=" * 96)
print("  PARAMETER PROVENANCE")
print("=" * 96)
for p in parameter_table():
    print(f"  {p.name:<46}{p.value:<34}[{p.source}]")

OUT.mkdir(parents=True, exist_ok=True)
(OUT / "stress_report.json").write_text(json.dumps({
    "scenarios": [asdict(r) for r in results],
    "archetypes": archetype_rows,
    "parameters": [asdict(p) for p in parameter_table()],
    "disclaimer": ("Stress multipliers are assumptions, not measured. The bank or NBFC "
                   "makes every lending decision."),
}, indent=2) + "\n", encoding="utf-8")
print()
print(f"wrote {(OUT / 'stress_report.json').relative_to(ROOT)}")
