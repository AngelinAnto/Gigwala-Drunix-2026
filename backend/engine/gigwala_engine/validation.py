"""Validation harness.

Three rules this module enforces on itself:

1. It refuses to call a random split a validation. If the batch holds a single
   observation window, there is no out-of-time holdout and it says so.
2. Every metric is reported with the sample size it was computed on.
3. The only label in the current data is a synthetic rule output. Metrics here
   measure agreement with that rule generator. They are not evidence of
   predictive power against real repayment outcomes.
"""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Sequence

import pandas as pd

from .contracts import WorkerRecord
from .engine import MODEL_VERSION, assess
from .ingest import parse_row
from .policy import Policy

POSITIVE_TIER = "SYNTHETIC_HIGH_STRESS"
GATED_TIER = "SYNTHETIC_NEEDS_MANUAL_REVIEW"
LABEL_PROVENANCE = "SYNTHETIC_RULE_BASED_DEMO_ONLY_NOT_GROUND_TRUTH"


def _auc(y_true: Sequence[int], scores: Sequence[float]) -> float | None:
    """Rank-based AUC with tie handling (no sklearn dependency)."""
    if len(y_true) != len(scores) or not y_true:
        return None
    pairs = sorted(zip(scores, y_true), key=lambda p: p[0])
    ranks = [0.0] * len(pairs)
    i = 0
    while i < len(pairs):
        j = i
        while j + 1 < len(pairs) and pairs[j + 1][0] == pairs[i][0]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[k] = avg
        i = j + 1
    pos = sum(1 for _, y in pairs if y == 1)
    neg = len(pairs) - pos
    if pos == 0 or neg == 0:
        return None
    rank_sum = sum(r for r, (_, y) in zip(ranks, pairs) if y == 1)
    return (rank_sum - pos * (pos + 1) / 2.0) / (pos * neg)


def _deciles(scores: Sequence[float], labels: Sequence[int], buckets: int = 10) -> list[dict]:
    if not scores:
        return []
    order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
    out = []
    size = max(1, math.ceil(len(order) / buckets))
    for b in range(buckets):
        chunk = order[b * size : (b + 1) * size]
        if not chunk:
            continue
        out.append(
            {
                "decile": b + 1,
                "n": len(chunk),
                "mean_risk_score": round(sum(scores[i] for i in chunk) / len(chunk), 2),
                "observed_high_stress_rate": round(sum(labels[i] for i in chunk) / len(chunk), 4),
            }
        )
    return out


def _window_check(rows: Sequence[WorkerRecord]) -> dict:
    windows = Counter((r.observation_start, r.observation_end) for r in rows)
    distinct = len(windows)
    return {
        "distinct_observation_windows": distinct,
        "time_split_possible": distinct > 1,
        "verdict": (
            "OUT_OF_TIME_HOLDOUT_AVAILABLE"
            if distinct > 1
            else "CROSS_SECTIONAL_ONLY_NO_TIME_SPLIT"
        ),
        "note": (
            "All rows share one 90-day observation window. A time-based holdout "
            "requires a second, later cohort window. Until that exists, no metric "
            "in this report is out-of-time."
            if distinct <= 1
            else "Multiple windows present; a time split is possible and should be used."
        ),
    }


def run_validation(
    input_path: str | Path,
    out_dir: str | Path,
    policy: Policy,
    salt: str,
) -> dict[str, Any]:
    df = pd.read_csv(input_path)
    if "synthetic_risk_tier" not in df.columns:
        raise ValueError("validation input must carry the synthetic_risk_tier column")

    records: list[WorkerRecord] = []
    tiers: list[str] = []
    for row in df.to_dict(orient="records"):
        records.append(parse_row(row))
        tiers.append(str(row["synthetic_risk_tier"]))

    assessments = [assess(r, policy, salt=salt, include_repayment=False) for r in records]

    # --- evaluable subset: drop the gated tier, which carries no ordinal label
    idx = [i for i, t in enumerate(tiers) if t != GATED_TIER and assessments[i].gai is not None]
    labels = [1 if tiers[i] == POSITIVE_TIER else 0 for i in idx]
    risk_scores = [100.0 - assessments[i].gai for i in idx]
    gais = [assessments[i].gai for i in idx]

    auc = _auc(labels, risk_scores)
    gini = (2 * auc - 1) if auc is not None else None

    # --- stability by cohort
    def cohort(key_fn) -> dict:
        buckets: dict[str, list[int]] = defaultdict(list)
        bucket_scores: dict[str, list[float]] = defaultdict(list)
        for k, i in enumerate(idx):
            key = key_fn(assessments[i], records[i])
            buckets[str(key)].append(labels[k])
            bucket_scores[str(key)].append(gais[k])
        out = {}
        for key in sorted(buckets):
            n = len(buckets[key])
            pos = sum(buckets[key])
            out[key] = {
                "n": n,
                "mean_gai": round(sum(bucket_scores[key]) / n, 2),
                "high_stress_rate": round(pos / n, 4),
                "thin_cohort": n < 30,
            }
        return out

    income_band = lambda a, r: ("low" if a.affordability.conservative_monthly_income_paise < 1_000_000
                                else "mid" if a.affordability.conservative_monthly_income_paise < 2_000_000
                                else "high")

    # --- swap-in / swap-out against an income-only view
    k = max(1, int(round(policy.swap_rate * len(idx))))
    by_gai = set(sorted(range(len(idx)), key=lambda j: gais[j], reverse=True)[:k])
    income_rank = sorted(
        range(len(idx)),
        key=lambda j: assessments[idx[j]].affordability.conservative_monthly_income_paise,
        reverse=True,
    )[:k]
    by_income = set(income_rank)
    swapped_in = sorted(by_gai - by_income)
    swapped_out = sorted(by_income - by_gai)

    report: dict[str, Any] = {
        "model_version": MODEL_VERSION,
        "policy_version": policy.version,
        "input": str(input_path),
        "label": {
            "column": "synthetic_risk_tier",
            "positive_class": POSITIVE_TIER,
            "provenance": LABEL_PROVENANCE,
            "warning": (
                "The label is generated by the upstream rule set. Discrimination "
                "and calibration below measure agreement with that generator, not "
                "predictive power over real repayment behaviour."
            ),
        },
        "sample": {
            "rows": len(records),
            "scored": sum(1 for a in assessments if a.gai is not None),
            "evaluable_for_discrimination": len(idx),
            "gated_excluded": sum(1 for t in tiers if t == GATED_TIER),
            "positive": sum(labels),
        },
        "split": _window_check(records),
        "discrimination": {
            "auc_risk_score_vs_high_stress": round(auc, 4) if auc is not None else None,
            "gini": round(gini, 4) if gini is not None else None,
            "n": len(idx),
            "orientation": "risk_score = 100 - GAI; higher means more stress",
        },
        "calibration": _deciles(risk_scores, labels),
        "stability": {
            "by_data_quality_flag": cohort(lambda a, r: r.text("data_quality_flag")),
            "by_income_band": cohort(income_band),
            "by_capacity_band": cohort(lambda a, r: a.capacity_band),
            "by_evidence_grade": cohort(lambda a, r: a.evidence_grade),
        },
        "swap": {
            "rate": policy.swap_rate,
            "selected_per_view": k,
            "swapped_in": len(swapped_in),
            "swapped_out": len(swapped_out),
            "interpretation": (
                "Among the workers an income-only ranking would put in the top slice, "
                "`swapped_out` fall below it once regularity, concentration and "
                "commitment are considered; `swapped_in` rise into it."
            ),
        },
        "routing_distribution": dict(sorted(Counter(a.routing for a in assessments).items())),
        "mean_gai_by_tier": {
            t: round(
                sum(a.gai for a, tt in zip(assessments, tiers) if tt == t and a.gai is not None)
                / max(1, sum(1 for a, tt in zip(assessments, tiers) if tt == t and a.gai is not None)),
                2,
            )
            for t in sorted(set(tiers))
        },
    }

    report["headline"] = {
        "evaluable_n": len(idx),
        "auc_vs_synthetic_label": report["discrimination"]["auc_risk_score_vs_high_stress"],
        "time_split": report["split"]["verdict"],
        "routing": report["routing_distribution"],
        "label_is_synthetic": True,
    }

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "validation_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (out / "validation_report.md").write_text(_to_markdown(report), encoding="utf-8")
    return report


def _to_markdown(r: dict) -> str:
    lines = [
        "# GigWala engine validation report",
        "",
        f"Model `{r['model_version']}` · policy `{r['policy_version']}`",
        "",
        "## Read this first",
        "",
        f"- Label: `{r['label']['column']}`, positive class `{r['label']['positive_class']}`.",
        f"- Provenance: `{r['label']['provenance']}`.",
        f"- {r['label']['warning']}",
        f"- Split: **{r['split']['verdict']}**. {r['split']['note']}",
        "",
        "## Sample",
        "",
        "| measure | value |",
        "|---|---|",
    ]
    for k, v in r["sample"].items():
        lines.append(f"| {k} | {v} |")
    lines += [
        "",
        "## Discrimination",
        "",
        f"- AUC (risk score vs high-stress): **{r['discrimination']['auc_risk_score_vs_high_stress']}** on n={r['discrimination']['n']}",
        f"- Gini: **{r['discrimination']['gini']}**",
        f"- Orientation: {r['discrimination']['orientation']}",
        "",
        "## Calibration (deciles of risk score)",
        "",
        "| decile | n | mean risk score | observed high-stress rate |",
        "|---|---|---|---|",
    ]
    for d in r["calibration"]:
        lines.append(f"| {d['decile']} | {d['n']} | {d['mean_risk_score']} | {d['observed_high_stress_rate']} |")
    lines += ["", "## Stability", ""]
    for name, group in r["stability"].items():
        lines += [f"### {name}", "", "| cohort | n | mean GAI | high-stress rate | thin |", "|---|---|---|---|---|"]
        for cohort, vals in group.items():
            lines.append(
                f"| {cohort} | {vals['n']} | {vals['mean_gai']} | {vals['high_stress_rate']} | "
                f"{'yes' if vals['thin_cohort'] else 'no'} |"
            )
        lines.append("")
    lines += [
        "## Swap-in / swap-out",
        "",
        f"- Top slice size: {r['swap']['selected_per_view']} of {r['sample']['evaluable_for_discrimination']} (rate {r['swap']['rate']})",
        f"- Swapped in: {r['swap']['swapped_in']} · swapped out: {r['swap']['swapped_out']}",
        f"- {r['swap']['interpretation']}",
        "",
        "## Routing distribution",
        "",
        "| routing | workers |",
        "|---|---|",
    ]
    for k, v in r["routing_distribution"].items():
        lines.append(f"| {k} | {v} |")
    lines += [
        "",
        "## What this report does not establish",
        "",
        "- It does not establish predictive power over real repayment outcomes; there is no real label yet.",
        "- It does not establish out-of-time stability; the batch is a single window.",
        "- It does not price, approve or decline anything.",
        "",
    ]
    return "\n".join(lines)
