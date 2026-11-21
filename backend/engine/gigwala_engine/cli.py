"""Command line entry points."""

from __future__ import annotations

import argparse
import csv
import json
import secrets
import sys
from collections import Counter
from pathlib import Path

from . import __version__
from .contracts import paise_to_inr
from .engine import DISCLAIMER, FEATURESET_VERSION, MODEL_VERSION, assess_batch
from .ingest import DataError, SchemaError, load_csv
from .policy import DEFAULT_POLICY, Policy


def _summary(records) -> dict:
    routings = Counter(r.routing for r in records)
    grades = Counter(r.evidence_grade for r in records)
    bands = Counter(r.capacity_band for r in records)
    gais = [r.gai for r in records if r.gai is not None]
    return {
        "model_version": MODEL_VERSION,
        "featureset_version": FEATURESET_VERSION,
        "policy_version": DEFAULT_POLICY.version,
        "workers": len(records),
        "gai_scored": len(gais),
        "gai_unscored": len(records) - len(gais),
        "gai_mean": round(sum(gais) / len(gais), 2) if gais else None,
        "routing": dict(sorted(routings.items())),
        "evidence_grade": dict(sorted(grades.items())),
        "capacity_band": dict(sorted(bands.items())),
        "band_sensitive_to_household_attribution": sum(
            1
            for r in records
            if r.capacity_band_per_capita is not None
            and r.capacity_band_per_capita != r.capacity_band
        ),
        "disclaimer": DISCLAIMER,
    }


def _cmd_assess(args: argparse.Namespace) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    policy = Policy.from_json_file(args.policy) if args.policy else DEFAULT_POLICY
    salt = Path(args.salt_file).read_text(encoding="utf-8").strip() if args.salt_file else args.salt
    if not salt:
        salt = secrets.token_hex(16)
        print(f"no salt supplied; generated a session salt (hashes will not be reproducible): {salt}",
              file=sys.stderr)

    records = list(load_csv(args.input, limit=args.limit))
    assessments = assess_batch(records, policy, salt=salt, as_of=args.as_of,
                               include_repayment=not args.no_repayment)

    # worker_id is taken from the input row order, never from the on-chain payload
    rows = []
    for a, rec in zip(assessments, records):
        row = a.to_row()
        row["worker_id"] = rec.worker_id
        rows.append(row)

    with (out / "assessments.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    # camelCase, closed key set: exactly what the contract accepts.
    with (out / "assessments_chaincode_input.jsonl").open("w", encoding="utf-8") as fh:
        for a in assessments:
            fh.write(json.dumps(a.to_chaincode_input(), sort_keys=True) + "\n")

    # fuller snake_case evidence pack, for analysts and the off-chain store
    with (out / "assessments_evidence_pack.jsonl").open("w", encoding="utf-8") as fh:
        for a in assessments:
            fh.write(json.dumps(a.to_payload(), sort_keys=True) + "\n")

    (out / "summary.json").write_text(json.dumps(_summary(assessments), indent=2) + "\n", encoding="utf-8")
    print(json.dumps(_summary(assessments), indent=2))
    return 0


def _cmd_policy(args: argparse.Namespace) -> int:
    policy = DEFAULT_POLICY
    if args.out:
        policy.save(args.out)
        print(f"wrote {args.out}")
    print(policy.to_json())
    print("placeholders requiring lender sign-off:", ", ".join(policy.placeholders()))
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    from .validation import run_validation

    report = run_validation(
        input_path=args.input,
        out_dir=args.out,
        policy=Policy.from_json_file(args.policy) if args.policy else DEFAULT_POLICY,
        salt=args.salt_file and Path(args.salt_file).read_text().strip() or args.salt or secrets.token_hex(8),
    )
    print(json.dumps(report["headline"], indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gigwala-engine", description="GigWala supplementary credit-assessment engine")
    parser.add_argument("--version", action="version", version=f"gigwala-engine {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("assess", help="produce an evidence pack per worker")
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--policy")
    p.add_argument("--salt")
    p.add_argument("--salt-file")
    p.add_argument("--as-of")
    p.add_argument("--limit", type=int)
    p.add_argument("--no-repayment", action="store_true")
    p.set_defaults(func=_cmd_assess)

    p = sub.add_parser("validate", help="validation harness against a labelled file")
    p.add_argument("--input", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--policy")
    p.add_argument("--salt")
    p.add_argument("--salt-file")
    p.set_defaults(func=_cmd_validate)

    p = sub.add_parser("policy", help="print or write the default policy")
    p.add_argument("--out")
    p.set_defaults(func=_cmd_policy)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (SchemaError, DataError) as exc:
        print(f"input rejected: {exc}", file=sys.stderr)
        return 2
