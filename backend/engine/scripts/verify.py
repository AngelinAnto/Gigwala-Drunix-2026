"""One command to check the engine and its output.

Two jobs:

  python scripts/verify.py --input data/layer_b_unlabeled_1000.csv
      Runs the invariants that matter and prints PASS/FAIL for each.

  python scripts/verify.py --inspect GW_SYN_V2_0002 --input data/layer_b_unlabeled_1000.csv
      Prints one worker's evidence pack in plain language, so you can read a
      result the way a credit officer would.

Exit code is 0 only when every check passes, so this can gate a release.
Needs only pandas, like the engine itself.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gigwala_engine import schema  # noqa: E402
from gigwala_engine.contracts import paise_to_inr  # noqa: E402
from gigwala_engine.digest import canonical_json, feature_digest  # noqa: E402
from gigwala_engine.engine import (FEATURESET_VERSION, ROUTING, assess,  # noqa: E402
                                   assess_batch)
from gigwala_engine.ingest import DataError, SchemaError, load_csv  # noqa: E402
from gigwala_engine.policy import DEFAULT_POLICY, Policy  # noqa: E402

BAND_ORDER = ["C1_STRONG", "C2_ADEQUATE", "C3_TIGHT", "C4_STRETCHED", "C5_NOT_SERVICEABLE"]
DECISION_WORDS = ("APPROV", "REJECT", "DECLIN", "ELIGIB", "SANCTION")
FORBIDDEN_IN_PAYLOAD = ("worker_id", "narration", "counterparty", "account", "phone",
                        "aadhaar", "gw_syn")


class Report:
    def __init__(self) -> None:
        self.failed = 0
        self.passed = 0
        self.skipped = 0

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        if ok:
            self.passed += 1
            mark = "PASS"
        else:
            self.failed += 1
            mark = "FAIL"
        print(f"  {mark}  {name:<50} {detail}")
        return ok

    def skip(self, name: str, why: str) -> None:
        self.skipped += 1
        print(f"  SKIP  {name:<50} {why}")

    def title(self, text: str) -> None:
        print(f"\n{text}\n" + "-" * len(text))


def read_salt(explicit: str | None) -> str:
    if explicit:
        return explicit
    salt_file = ROOT / "data" / ".salt"
    if salt_file.exists():
        return salt_file.read_text(encoding="utf-8").strip()
    return "verify-session-salt"


# ---------------------------------------------------------------- inspection
def inspect(worker_id: str, input_path: Path, salt: str, policy: Policy) -> int:
    match = None
    for rec in load_csv(input_path):
        if rec.worker_id == worker_id:
            match = rec
            break
    if match is None:
        print(f"worker {worker_id} not found in {input_path}")
        return 2

    a = assess(match, policy, salt=salt)
    af = a.affordability

    def line(label: str, value: str) -> None:
        print(f"  {label:<26}{value}")

    print("=" * 78)
    print(f"  WORKER {match.worker_id}   (identifier never leaves this machine)")
    print("=" * 78)
    line("Observation window", f"{a.observation_start} to {a.observation_end}")
    line("Requested", f"INR {paise_to_inr(a.requested_loan_paise):,.0f} "
                      f"over {a.requested_tenure_days} days")
    line("Assessable income", f"INR {paise_to_inr(af.conservative_monthly_income_paise):,.0f} "
                              f"/ month (verified streams only)")
    line("Essential outflow", f"INR {paise_to_inr(af.essential_outflow_30d_paise):,.0f} / month")
    line("Existing repayments", f"INR {paise_to_inr(af.existing_obligations_30d_paise):,.0f} / month")
    line("Disposable", f"INR {paise_to_inr(af.disposable_30d_paise):,.0f} / month")
    line("Buffer kept back", f"INR {paise_to_inr(af.buffer_reserve_paise):,.0f}")
    line("Can service", f"INR {paise_to_inr(af.max_sustainable_instalment_paise):,.0f} / month")
    line("Instalment needed", f"INR {paise_to_inr(af.proposed_instalment_paise):,.0f} / month")
    coverage = f"{af.coverage_ratio:.2f}" if af.coverage_ratio is not None else "not measurable"
    line("Coverage ratio", coverage)

    print()
    print(f"  CAPACITY BAND   {a.capacity_band}")
    if a.capacity_band_per_capita and a.capacity_band_per_capita != a.capacity_band:
        print(f"                  {a.capacity_band_per_capita} if household spend is shared per capita")
    print(f"  EVIDENCE GRADE  {a.evidence_grade}")
    print(f"  ROUTING         {a.routing}")
    gai = f"{a.gai:.1f} / 100" if a.gai is not None else "not scored (too little evidence)"
    print(f"  GAI             {gai}")

    print()
    print("  WHY, in the worker's own words")
    for code in a.reason_codes:
        print(f"    [{code.severity:<8}] {code.worker_text}")
    if a.flags:
        print(f"\n  flags: {', '.join(a.flags)}")

    if a.repayment:
        r = a.repayment
        print()
        print(f"  REPAYMENT  principal only, capped at {r.deduction_cap_pct:.0%} of each week's inflow")
        print(f"    projected weekly inflow   INR {paise_to_inr(r.projected_weekly_inflow_paise):,.0f}")
        print(f"    scheduled weeks           {len(r.weeks)}")
        for s in r.scenarios:
            clear = f"{s.weeks_to_clear} weeks" if s.weeks_to_clear else "does not clear in the limit"
            print(f"    {s.label:<18} {clear:<28} max deduction {s.max_deduction_share:.0%}")

    print()
    print("  WHAT THIS IS NOT")
    print("    Not a credit decision, score, approval, rejection or eligibility verdict.")
    print("    The bank or NBFC makes every lending decision under its own policy.")
    print()
    print(f"  assessment id   {a.assessment_id}")
    print(f"  feature digest  {a.feature_digest[:32]}...")
    print(f"  payload fields  {len(a.to_chaincode_input())} (closed set)")
    print("=" * 78)
    return 0


# ---------------------------------------------------------------- checks
def run_checks(input_path: Path, salt: str, policy: Policy, limit: int | None) -> int:
    rep = Report()
    print("=" * 78)
    print("  GIGWALA ENGINE VERIFICATION")
    print(f"  input  {input_path}")
    print(f"  engine {FEATURESET_VERSION} / {policy.version}")
    print("=" * 78)

    rep.title("1. The input matches the feature contract")
    try:
        records = list(load_csv(input_path, limit=limit))
        rep.check("every row parses against the 63-column schema", True,
                  f"{len(records)} workers")
    except (SchemaError, DataError) as exc:
        rep.check("every row parses against the 63-column schema", False, str(exc))
        print("\nCannot continue: fix the input first.")
        return 1

    header = list(schema.columns())
    rep.check("schema carries exactly 63 columns", len(header) == 63, f"{len(header)} columns")
    rep.check("no synthetic label column is in the scoring path",
              not (set(header) & schema.LABEL_FIELDS), "synthetic_* absent")

    rep.title("2. The engine runs and stays deterministic")
    first = assess_batch(records, policy, salt=salt, include_repayment=False)
    second = assess_batch(records, policy, salt=salt, include_repayment=False)
    same_ids = all(a.assessment_id == b.assessment_id for a, b in zip(first, second))
    same_payloads = all(canonical_json(a.to_payload()) == canonical_json(b.to_payload())
                        for a, b in zip(first, second))
    rep.check("same input gives the same assessment id", same_ids)
    rep.check("same input gives the same payload, byte for byte", same_payloads)

    recomputed = sum(
        1 for r, a in zip(records, first)
        if feature_digest(r.features, FEATURESET_VERSION) == a.feature_digest
    )
    rep.check("feature digests reproduce from the raw features",
              recomputed == len(records), f"{recomputed}/{len(records)}")

    rep.title("3. The output is evidence, not a decision")
    bad_routing = [a.routing for a in first if a.routing not in ROUTING]
    rep.check("every routing value is a known one", not bad_routing,
              f"{len(ROUTING)} allowed, none mean approve/reject")
    decision_words = [
        w for a in first
        for value in (a.routing, a.capacity_band)
        for w in DECISION_WORDS if w in value.upper()
    ]
    rep.check("no routing or band contains a decision word", not decision_words)
    rep.check("every pack carries the lender-decides disclaimer",
              all("bank or NBFC" in a.disclaimer for a in first))

    rep.title("4. Privacy holds")
    leaks = []
    for r, a in zip(records, first):
        text = canonical_json(a.to_chaincode_input()).lower()
        if r.worker_id.lower() in text:
            leaks.append("worker id")
        for token in FORBIDDEN_IN_PAYLOAD:
            if token in text:
                leaks.append(token)
    rep.check("no identifier in the on-chain payload", not leaks,
              ", ".join(sorted(set(leaks))[:4]) if leaks else "18 fields, all hashes and codes")
    hashes = {len(a.worker_hash) for a in first}
    rep.check("worker hashes are 64-char hex", hashes == {64}, f"lengths {sorted(hashes)}")
    differing = sum(1 for r, a in zip(records, first) if a.worker_hash == r.worker_id)
    rep.check("no worker hash equals its raw id", differing == 0)

    rep.title("5. The scoring logic behaves")
    complete_unscored = [
        r.worker_id for r, a in zip(records, first)
        if r.text("data_quality_flag") == "COMPLETE" and a.gai is None
    ]
    rep.check("no complete-coverage worker is left unscored", not complete_unscored,
              f"{len(complete_unscored)} found" if complete_unscored else "")
    gai_range = all(0 <= a.gai <= 100 for a in first if a.gai is not None)
    rep.check("every GAI sits in 0-100", gai_range)
    non_complete_bad = [
        a.routing for r, a in zip(records, first)
        if r.text("data_quality_flag") not in (None, "COMPLETE")
        and a.routing != "MANUAL_REVIEW_REQUIRED_DATA_QUALITY"
    ]
    rep.check("every non-complete profile routes to a human", not non_complete_bad,
              f"{len(non_complete_bad)} exceptions")
    band_ok = all(
        BAND_ORDER.index(a.capacity_band_per_capita) <= BAND_ORDER.index(a.capacity_band)
        for a in first if a.capacity_band_per_capita
    )
    rep.check("per-capita attribution never worsens the band", band_ok)

    rep.title("6. The repayment schedule holds its promises")
    with_plans = assess_batch(records, policy, salt=salt, include_repayment=True)
    cap = policy.deduction_cap_pct_of_inflow
    over_cap = 0
    non_monotonic = 0
    for a in with_plans:
        plan = a.repayment
        if not plan:
            continue
        balances = [w.outstanding_after_paise for w in plan.weeks]
        if any(w.deduction_paise > round(w.projected_inflow_paise * cap) + 1 for w in plan.weeks):
            over_cap += 1
        if balances != sorted(balances, reverse=True):
            non_monotonic += 1
    rep.check(f"no weekly deduction exceeds the {cap:.0%} cap", over_cap == 0,
              f"{over_cap} plans breached" if over_cap else "")
    rep.check("outstanding balance only ever falls", non_monotonic == 0,
              f"{non_monotonic} plans" if non_monotonic else "")
    rep.check("every plan states its assumptions",
              all(len(a.repayment.assumptions) >= 5 for a in with_plans if a.repayment))

    rep.title("7. The delivered output file agrees with a fresh run")
    out_csv = ROOT / "out" / "run_1000" / "assessments.csv"
    if out_csv.exists():
        import pandas as pd
        df = pd.read_csv(out_csv)
        rep.check("output file has one row per worker", len(df) == len(records),
                  f"{len(df)} rows")
        if len(df) == len(records):
            merged = list(zip(df.itertuples(), first))
            id_ok = sum(1 for (row, a) in merged if row.assessment_id == a.assessment_id)
            rep.check("assessment ids match a fresh run", id_ok == len(records),
                      f"{id_ok}/{len(records)}")
            band_ok2 = sum(1 for (row, a) in merged if row.capacity_band == a.capacity_band)
            rep.check("capacity bands match a fresh run", band_ok2 == len(records),
                      f"{band_ok2}/{len(records)}")
    else:
        rep.skip("output file agrees with a fresh run", "out/run_1000/assessments.csv absent")

    print()
    print("=" * 78)
    print(f"  {rep.passed} passed, {rep.failed} failed, {rep.skipped} skipped")
    print("=" * 78)
    if rep.failed == 0:
        print("  The engine is behaving. That is not the same as the model being")
        print("  validated: there is still no real repayment outcome to test against.")
    else:
        print("  Do not ship this build. Fix the failing check first.")
    return 0 if rep.failed == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="Check the GigWala engine and its output")
    ap.add_argument("--input", default=str(ROOT / "data" / "layer_b_unlabeled_1000.csv"))
    ap.add_argument("--inspect", metavar="WORKER_ID", help="print one worker's evidence pack")
    ap.add_argument("--salt", help="override the salt in data/.salt")
    ap.add_argument("--policy", help="path to a policy JSON")
    ap.add_argument("--limit", type=int, help="only read the first N rows")
    args = ap.parse_args()

    salt = read_salt(args.salt)
    policy = Policy.from_json_file(args.policy) if args.policy else DEFAULT_POLICY
    input_path = Path(args.input)

    if args.inspect:
        return inspect(args.inspect, input_path, salt, policy)
    return run_checks(input_path, salt, policy, args.limit)


if __name__ == "__main__":
    raise SystemExit(main())
