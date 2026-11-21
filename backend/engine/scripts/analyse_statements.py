"""Analyse one worker's statements end to end, from PDFs to an evidence pack.

    python scripts/analyse_statements.py \
        --worker GW_KARTHIK --loan 12000 --tenure 45 \
        --statement aug2026.pdf --statement sep2026.pdf --statement oct2026.pdf \
        [--platform payout.csv] [--json out.json]

Prints the reconciliation for each file, the chaining check, the 63-column row,
and the engine's reading. Refuses to continue if any file fails reconciliation.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gigwala_engine.engine import assess
from gigwala_engine.ingest import parse_row
from gigwala_engine.policy import DEFAULT_POLICY

from gigwala_statements.aggregate import aggregate
from gigwala_statements.canonical import StatementError, combine, reconcile, require_reconciled
from gigwala_statements.parsers import parse


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", required=True)
    ap.add_argument("--loan", type=float, required=True, help="requested amount in INR")
    ap.add_argument("--tenure", type=int, required=True, help="requested tenure in days")
    ap.add_argument("--statement", action="append", required=True,
                    help="bank statement (csv/xlsx/pdf); repeat for each month")
    ap.add_argument("--platform", help="platform payout statement (csv/xlsx/pdf)")
    ap.add_argument("--salt", default="statement-salt")
    ap.add_argument("--json", help="write the full result to this path")
    args = ap.parse_args()

    print("=" * 78)
    print(f"  WORKER {args.worker}   loan INR {args.loan:,.0f} over {args.tenure} days")
    print("=" * 78)

    parsed = []
    for path in args.statement:
        statement = parse(path, args.worker, "BANK_STATEMENT", args.salt)
        report = require_reconciled(statement)          # raises on a broken parse
        parsed.append(statement)
        print(f"  {Path(path).name:<38} {len(statement.transactions):>3} txns  "
              f"{statement.period[0]} to {statement.period[1]}  {report['status']}")

    merged = combine(parsed)
    merged_report = reconcile(merged)
    print(f"\n  merged ledger: {len(merged.transactions)} transactions, "
          f"{merged.period[0]} to {merged.period[1]}")
    print(f"  opening {merged.opening_balance:,.2f} + credits {merged.credits():,.2f} "
          f"- debits {merged.debits():,.2f} = {merged.closing_balance:,.2f} "
          f"({merged_report['status']}, gap {merged_report['gap']})")

    if args.platform:
        payout = parse(args.platform, args.worker, "PLATFORM_STATEMENT", args.salt)
        from scripts.statement_demo import drop_bank_lines_covered_by_platform
        merged, dropped = drop_bank_lines_covered_by_platform(merged, payout)
        merged = combine([merged, payout])
        print(f"  platform statement merged: {len(payout.transactions)} payouts, "
              f"{dropped} bank lines replaced by the platform's own record")

    result = aggregate(merged.transactions, args.worker, merged.period[0], merged.period[1],
                       args.loan, args.tenure)
    d = result.diagnostics
    print(f"\n  income 90d          INR {d['income_total_90d_inr']:>12,.2f}")
    print(f"  verified share      {d['income_verification_rate']:.0%}")
    print(f"  months of history   {result.row['months_of_history']}")
    print(f"  unclassified share  {d['unclassified_share']:.1%}")
    print(f"  data quality        {d['data_quality_flag']}: {d['data_quality_reason']}")

    assessment = assess(parse_row(result.row), DEFAULT_POLICY, salt=args.salt)
    print(f"\n  capacity band       {assessment.capacity_band}")
    print(f"  evidence grade      {assessment.evidence_grade}")
    print(f"  routing             {assessment.routing}")
    print(f"  GAI                 {assessment.gai if assessment.gai is not None else 'not scored'}")
    print("\n  reasons, in the worker's words:")
    for code in assessment.reason_codes:
        print(f"    [{code.severity:<8}] {code.worker_text}")

    print(f"\n  assessment id       {assessment.assessment_id}")
    print(f"  feature digest      {assessment.feature_digest[:32]}...")
    print("\n  Not a credit decision. The bank or NBFC makes every lending decision.")

    if args.json:
        payload = {
            "worker": args.worker,
            "reconciliation": merged_report,
            "diagnostics": d,
            "feature_row": {k: (None if v == "" else v) for k, v in result.row.items()},
            "assessment": assessment.to_payload(),
        }
        Path(args.json).write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
        print(f"\n  wrote {args.json}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except StatementError as exc:
        print(f"\n  REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(2)
