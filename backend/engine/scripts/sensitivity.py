"""How much does the household-spend attribution assumption move the output?

Run: python scripts/sensitivity.py data/layer_b_unlabeled_1000.csv
"""
from __future__ import annotations

import sys
from collections import Counter

sys.path.insert(0, ".")
from gigwala_engine.engine import assess_batch
from gigwala_engine.ingest import load_csv
from gigwala_engine.policy import Policy

path = sys.argv[1]
records = list(load_csv(path))
print(f"{'attribution':>12} | {'band distribution':<70} | mean GAI")
print("-" * 100)
for attribution in (1.0, 0.8, 0.6, 0.4):
    policy = Policy(household_spend_attribution=attribution)
    out = assess_batch(records, policy, salt="sensitivity", include_repayment=False)
    bands = Counter(a.capacity_band for a in out)
    gais = [a.gai for a in out if a.gai is not None]
    dist = "  ".join(f"{k.split('_')[0]}:{v}" for k, v in sorted(bands.items()))
    print(f"{attribution:>12} | {dist:<70} | {sum(gais)/len(gais):.2f}")
