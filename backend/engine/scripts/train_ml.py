"""Train the ML scorecard against the simulated label and report honestly.

Run: python scripts/train_ml.py
Writes to out/ml/: model.json, model_card.md, training_report.json, iv_table.csv
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gigwala_engine.engine import assess  # noqa: E402
from gigwala_engine.ingest import load_csv  # noqa: E402
from gigwala_engine.policy import DEFAULT_POLICY  # noqa: E402

from gigwala_ml import evaluate  # noqa: E402
from gigwala_ml.dataset import build, time_split  # noqa: E402
from gigwala_ml.labels import LabelContract, SimulationParams, simulate_population  # noqa: E402
from gigwala_ml.model import SyntheticLabelError, iv_report, train  # noqa: E402
from gigwala_ml.model_card import render  # noqa: E402
from gigwala_ml.population import bootstrap, cohort_months, parameter_table  # noqa: E402

OUT = ROOT / "out" / "ml"
SALT = (ROOT / "data" / ".salt").read_text().strip() if (ROOT / "data" / ".salt").exists() else "ml-salt"

records = list(load_csv(ROOT / "data" / "layer_b_unlabeled_1000.csv"))
population = bootstrap(records, n=len(records), seed=20261121)
cohorts = cohort_months(population)

print(f"population   : {len(population)} workers bootstrapped from {len(records)} real rows")
print(f"cohorts      : months {min(cohorts)}..{max(cohorts)}")

params = SimulationParams(seed=20261121)
outcomes = simulate_population(population, params, cohort_month=lambda i: cohorts[i])
contract = LabelContract()
offered = [o for o in outcomes if o.offered]
excluded = len(outcomes) - len(offered)
rate = sum(o.event for o in offered) / max(len(offered), 1)
print(f"label        : {contract.name} | provenance {contract.provenance}")
print(f"offered      : {len(offered)} of {len(outcomes)} (excluded {excluded}: no loan sizeable to capacity)")
print(f"base rate    : {rate:.3f} ({sum(o.event for o in offered)} events of {len(offered)})")

matrix = build(population, outcomes, DEFAULT_POLICY)
print(f"matrix       : {matrix.X.shape[0]} rows x {matrix.X.shape[1]} features")

train_m, test_m, split_kind = time_split(matrix, train_cohorts=8)
print(f"split        : {split_kind} | train {len(train_m)} test {len(test_m)}")

# guard rail, demonstrated on purpose
try:
    train(train_m, contract)
    print("GUARD RAIL FAILED: synthetic training was allowed without a flag")
    raise SystemExit(1)
except SyntheticLabelError:
    print("guard rail   : refused to train on a simulated label without allow_synthetic")

card = train(train_m, contract, allow_synthetic=True)

p_train = card.predict_proba(train_m)
p_test = card.predict_proba(test_m)

train_summary = evaluate.summarise(train_m.y, p_train)
baseline_test = np.array([100.0 - (assess(r, DEFAULT_POLICY, salt=SALT,
                                          include_repayment=False).gai or 0.0)
                          for r in population[:0]])  # placeholder, computed below

# baseline: the engine's GAI as a risk ranking, on the same test rows
by_id = {r.worker_id: r for r in population}
test_records = [by_id[w] for w in test_m.worker_ids]
gai_scores = []
for rec in test_records:
    a = assess(rec, DEFAULT_POLICY, salt=SALT, include_repayment=False)
    gai_scores.append(100.0 - (a.gai if a.gai is not None else 0.0))

test_summary = evaluate.summarise(test_m.y, p_test, baseline=np.array(gai_scores))
calib = evaluate.calibration(test_m.y, p_test)
psi_value = evaluate.psi(p_train, p_test)
psi_label = evaluate.psi_band(psi_value)

OUT.mkdir(parents=True, exist_ok=True)
card.save(OUT / "model.json")

report = {
    "model_version": card.version,
    "label": {
        "name": contract.name, "event": contract.event,
        "provenance": contract.provenance, "is_synthetic": contract.is_synthetic,
        "base_rate": round(rate, 4),
        "offered": len(offered), "excluded_no_loan": excluded,
    },
    "simulation": {"months": params.months, "seed": params.seed,
                   "notes": list(params.notes)},
    "population": {"n": len(population), "method": "bootstrap of real Layer B rows",
                   "parameters": [p.__dict__ for p in parameter_table()]},
    "split": split_kind,
    "train": train_summary,
    "test": test_summary,
    "calibration": calib,
    "psi": {"value": round(psi_value, 4), "band": psi_label},
    "features": iv_report(card),
    "lift": evaluate.lift_table(test_m.y, p_test),
    "disclaimer": ("Trained on a simulated label. Metrics measure agreement with the "
                   "simulator, not credit risk. The bank or NBFC makes every lending decision."),
}
(OUT / "training_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

card_md = render(card, contract, train_summary, test_summary, calib, psi_value, psi_label, split_kind)
(OUT / "model_card.md").write_text(card_md, encoding="utf-8")

import csv
with (OUT / "iv_table.csv").open("w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=["feature", "iv", "strength", "monotonic", "coefficient"])
    w.writeheader()
    w.writerows(iv_report(card))

print()
print(f"test AUC     : {test_summary['auc']}   Gini {test_summary['gini']}   KS {test_summary['ks']}")
print(f"engine GAI   : AUC {test_summary.get('baseline_auc')} on the same rows")
swap = test_summary.get("swap_vs_baseline", {})
print(f"swap vs GAI  : {swap.get('swapped_in')} in / {swap.get('swapped_out')} out of {swap.get('slice')}")
print(f"PSI          : {psi_value:.4f} ({psi_label})")
print()
print("top features by IV:")
for row in iv_report(card)[:6]:
    print(f"  {row['feature']:<26} IV {row['iv']:.3f}  {row['strength']}")
print()
print(f"wrote {OUT.relative_to(ROOT)}/model.json, model_card.md, training_report.json, iv_table.csv")
