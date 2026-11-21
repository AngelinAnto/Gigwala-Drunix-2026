"""Evaluation: discrimination, calibration, stability and the lender's question."""

from __future__ import annotations

from typing import Sequence

import numpy as np


def auc(y_true: Sequence[int], scores: Sequence[float]) -> float | None:
    """Rank-based AUC with tie handling. No sklearn dependency."""
    y = np.asarray(y_true)
    s = np.asarray(scores, dtype=float)
    if len(y) != len(s) or len(y) == 0:
        return None
    order = np.argsort(s, kind="mergesort")
    s_sorted, y_sorted = s[order], y[order]

    ranks = np.empty(len(s), dtype=float)
    i = 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and s_sorted[j + 1] == s_sorted[i]:
            j += 1
        ranks[i:j + 1] = (i + j) / 2.0 + 1.0
        i = j + 1

    pos = int(y_sorted.sum())
    neg = len(y_sorted) - pos
    if pos == 0 or neg == 0:
        return None
    rank_sum = ranks[y_sorted == 1].sum()
    return float((rank_sum - pos * (pos + 1) / 2.0) / (pos * neg))


def gini(auc_value: float | None) -> float | None:
    return None if auc_value is None else 2 * auc_value - 1


def ks(y_true: Sequence[int], scores: Sequence[float]) -> float:
    """Kolmogorov-Smirnov: the largest gap between the good and bad score CDFs."""
    y = np.asarray(y_true)
    s = np.asarray(scores, dtype=float)
    if len(y) == 0 or y.sum() == 0 or y.sum() == len(y):
        return 0.0
    order = np.argsort(s, kind="mergesort")
    y_sorted = y[order]
    cum_bad = np.cumsum(y_sorted == 1) / (y_sorted == 1).sum()
    cum_good = np.cumsum(y_sorted == 0) / (y_sorted == 0).sum()
    return float(np.max(np.abs(cum_bad - cum_good)))


def calibration(y_true: Sequence[int], proba: Sequence[float], buckets: int = 10) -> list[dict]:
    """Predicted vs realised, by decile of predicted risk."""
    y = np.asarray(y_true)
    p = np.asarray(proba, dtype=float)
    if len(y) == 0:
        return []
    order = np.argsort(-p, kind="mergesort")
    size = max(1, int(np.ceil(len(order) / buckets)))
    out = []
    for b in range(buckets):
        chunk = order[b * size:(b + 1) * size]
        if len(chunk) == 0:
            continue
        out.append({
            "decile": b + 1,
            "n": int(len(chunk)),
            "mean_predicted": round(float(p[chunk].mean()), 4),
            "observed_rate": round(float(y[chunk].mean()), 4),
            "gap": round(float(p[chunk].mean() - y[chunk].mean()), 4),
        })
    return out


def psi(expected: Sequence[float], actual: Sequence[float], buckets: int = 10) -> float:
    """Population Stability Index between two score distributions."""
    e = np.asarray(expected, dtype=float)
    a = np.asarray(actual, dtype=float)
    if len(e) < buckets or len(a) < buckets:
        return 0.0
    edges = np.unique(np.percentile(e, np.linspace(0, 100, buckets + 1)))
    if len(edges) < 3:
        return 0.0
    e_hist, _ = np.histogram(e, bins=edges)
    a_hist, _ = np.histogram(a, bins=edges)
    e_pct = np.clip(e_hist / max(e_hist.sum(), 1), 1e-6, None)
    a_pct = np.clip(a_hist / max(a_hist.sum(), 1), 1e-6, None)
    return float(np.sum((a_pct - e_pct) * np.log(a_pct / e_pct)))


def psi_band(value: float) -> str:
    """Conventional reading: <0.1 stable, 0.1-0.25 watch, >0.25 shifted."""
    if value < 0.10:
        return "stable"
    if value < 0.25:
        return "watch"
    return "shifted"


def lift_table(y_true: Sequence[int], proba: Sequence[float], buckets: int = 5) -> list[dict]:
    y = np.asarray(y_true)
    p = np.asarray(proba, dtype=float)
    base = float(y.mean()) if len(y) else 0.0
    order = np.argsort(-p, kind="mergesort")
    size = max(1, int(np.ceil(len(order) / buckets)))
    out = []
    for b in range(buckets):
        chunk = order[b * size:(b + 1) * size]
        if len(chunk) == 0:
            continue
        rate = float(y[chunk].mean())
        out.append({
            "bucket": b + 1,
            "n": int(len(chunk)),
            "event_rate": round(rate, 4),
            "lift_vs_base": round(rate / base, 3) if base else None,
        })
    return out


def approval_swap(y_true: Sequence[int], model_scores: Sequence[float],
                  baseline_scores: Sequence[float], rate: float = 0.5) -> dict:
    """The lender's question: who moves into and out of the approved slice?"""
    y = np.asarray(y_true)
    m = np.asarray(model_scores, dtype=float)
    b = np.asarray(baseline_scores, dtype=float)
    k = max(1, int(round(rate * len(m))))
    model_top = set(np.argsort(-m, kind="mergesort")[:k].tolist())
    base_top = set(np.argsort(-b, kind="mergesort")[:k].tolist())

    swapped_in = sorted(model_top - base_top)
    swapped_out = sorted(base_top - model_top)
    return {
        "rate": rate,
        "slice": k,
        "swapped_in": len(swapped_in),
        "swapped_out": len(swapped_out),
        "event_rate_model_slice": round(float(y[list(model_top)].mean()), 4) if model_top else None,
        "event_rate_baseline_slice": round(float(y[list(base_top)].mean()), 4) if base_top else None,
    }


def summarise(y_true: Sequence[int], proba: Sequence[float],
              baseline: Sequence[float] | None = None) -> dict:
    a = auc(y_true, proba)
    out = {
        "n": len(y_true),
        "events": int(np.sum(y_true)),
        "base_rate": round(float(np.mean(y_true)), 4) if len(y_true) else None,
        "auc": round(a, 4) if a is not None else None,
        "gini": round(gini(a), 4) if a is not None else None,
        "ks": round(ks(y_true, proba), 4),
    }
    if baseline is not None:
        ba = auc(y_true, baseline)
        out["baseline_auc"] = round(ba, 4) if ba is not None else None
        out["swap_vs_baseline"] = approval_swap(y_true, proba, baseline)
    return out
