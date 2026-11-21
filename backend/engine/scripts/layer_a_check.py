"""Layer A vs Layer B consistency check.

The V1 ledger uses GW_SYN_0001-style ids and the V2 feature set uses
GW_SYN_V2_0001, so rows cannot be joined. That blocks a per-worker feature
recompute. It does not block a batch-level conservation check, which is what
catches a double count or a dropped bucket.

Run: python scripts/layer_a_check.py <layer_a.csv> <layer_b.csv>
"""
from __future__ import annotations

import sys

import pandas as pd

CREDIT_BUCKETS_90D = [
    "verified_platform_income_90d_inr",
    "verified_customer_payment_income_90d_inr",
    "verified_tips_90d_inr",
    "other_verified_work_income_90d_inr",
    "worker_confirmed_platform_income_90d_inr",
    "worker_confirmed_customer_payment_income_90d_inr",
    "worker_confirmed_tips_90d_inr",
    "other_worker_confirmed_work_income_90d_inr",
    "probable_platform_income_90d_inr",
    "probable_customer_payment_income_90d_inr",
    "probable_tips_90d_inr",
    "probable_other_work_income_90d_inr",
    "non_income_credits_90d_inr",
    "unclassified_work_credits_90d_inr",
    "unclassified_other_credits_90d_inr",
]


def main(layer_a_path: str, layer_b_path: str) -> int:
    a = pd.read_csv(layer_a_path)
    b = pd.read_csv(layer_b_path)

    credits = a[a["direction"].str.upper() == "CREDIT"]
    total_a = float(credits["amount_inr"].sum())

    missing = [c for c in CREDIT_BUCKETS_90D if c not in b.columns]
    if missing:
        raise SystemExit(f"Layer B is missing bucket columns: {missing}")
    total_b = float(b[CREDIT_BUCKETS_90D].fillna(0).sum().sum())

    print("== batch totals ==")
    print(f"Layer A credit rows        : {len(credits):,}")
    print(f"Layer A credit total (INR) : {total_a:,.2f}")
    print(f"Layer B 15-bucket total    : {total_b:,.2f}")
    print(f"difference (INR)           : {total_a - total_b:,.2f}")
    print(f"relative difference        : {abs(total_a - total_b) / total_a:.6%}")
    print()

    print("== per-worker transaction count (all rows) ==")
    a_counts = a.groupby("worker_id").size()
    b_counts = b["transaction_count_90d"]
    print(f"Layer A  mean={a_counts.mean():.2f} median={a_counts.median():.0f} n={len(a_counts)}")
    print(f"Layer B  mean={b_counts.mean():.2f} median={b_counts.median():.0f} n={len(b_counts)}")
    print(f"means differ by {abs(a_counts.mean() - b_counts.mean()) / b_counts.mean():.2%}")
    print()

    print("== per-worker credit count ==")
    a_credits = credits.groupby("worker_id").size()
    b_credits = b["verified_work_credit_count_30d"]
    print(f"Layer A (90d) mean={a_credits.mean():.2f} median={a_credits.median():.0f}")
    print(f"Layer B (30d) mean={b_credits.mean():.2f} median={b_credits.median():.0f}")
    print()

    print("== id spaces ==")
    a_ids, b_ids = set(a["worker_id"].unique()), set(b["worker_id"].unique())
    print(f"Layer A ids: {len(a_ids)} e.g. {sorted(a_ids)[:2]}")
    print(f"Layer B ids: {len(b_ids)} e.g. {sorted(b_ids)[:2]}")
    print(f"overlap    : {len(a_ids & b_ids)}")
    print()
    print("Verdict: row-level join is impossible on these files, so no per-worker")
    print("feature recompute was run. The batch total is the only cross-check available.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
