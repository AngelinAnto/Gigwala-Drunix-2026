"""Weight-of-evidence binning.

Credit scorecards are binned logistic models for a reason: every bin is a
statement a credit officer can read and an auditor can challenge. A gradient
boosting model on the same data would score better and explain nothing, and in
lending the explanation is the product.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

MISSING = -1
MIN_BIN_COUNT = 20
SMOOTHING = 0.5


@dataclass
class Binner:
    """Quantile bins with a dedicated missing bin, plus their WOE values."""

    name: str
    edges: list[float] = field(default_factory=list)
    woe: list[float] = field(default_factory=list)   # index 0 = missing, 1..k = bins
    iv: float = 0.0
    monotonic: bool = True
    counts: list[int] = field(default_factory=list)

    def assign(self, values: np.ndarray) -> np.ndarray:
        idx = np.full(len(values), MISSING, dtype=int)
        present = ~np.isnan(values)
        idx[present] = np.digitize(values[present], self.edges[1:-1], right=False)
        return idx

    def transform(self, values: np.ndarray) -> np.ndarray:
        idx = self.assign(values)
        out = np.zeros(len(values))
        for i, b in enumerate(idx):
            out[i] = self.woe[min(b + 1, len(self.woe) - 1)]
        return out


def fit_binner(name: str, values: np.ndarray, y: np.ndarray, bins: int = 5) -> Binner:
    present = values[~np.isnan(values)]
    if len(present) < MIN_BIN_COUNT * 2:
        return Binner(name=name, edges=[], woe=[0.0], counts=[len(values)])

    quantiles = np.linspace(0, 100, bins + 1)
    edges = np.unique(np.percentile(present, quantiles))
    if len(edges) < 3:
        return Binner(name=name, edges=[float(edges[0]), float(edges[-1])],
                      woe=[0.0, 0.0], counts=[len(values)])

    binner = Binner(name=name, edges=[float(e) for e in edges])
    idx = binner.assign(values)

    total_bad = y.sum()
    total_good = len(y) - total_bad
    k = len(edges) + 1  # bins + missing

    woe, counts, iv = [], [], 0.0
    for b in range(-1, k - 1):
        mask = idx == b
        n = int(mask.sum())
        counts.append(n)
        bad = int(y[mask].sum())
        good = n - bad
        bad_rate = (bad + SMOOTHING) / (total_bad + 2 * SMOOTHING)
        good_rate = (good + SMOOTHING) / (total_good + 2 * SMOOTHING)
        w = math.log(bad_rate / good_rate) if bad_rate > 0 and good_rate > 0 else 0.0
        woe.append(round(w, 6))
        iv += (bad_rate - good_rate) * w

    binner.woe = woe
    binner.counts = counts
    binner.iv = round(iv, 6)

    body = woe[1:]
    diffs = np.diff(body)
    binner.monotonic = bool(np.all(diffs >= 0) or np.all(diffs <= 0))
    return binner


def information_values(binners: dict[str, Binner]) -> dict[str, float]:
    return {k: b.iv for k, b in binners.items()}


def iv_strength(iv: float) -> str:
    """The conventional Siddiqi bands. Reported as a convention, not a law."""
    if iv < 0.02:
        return "unpredictive"
    if iv < 0.1:
        return "weak"
    if iv < 0.3:
        return "medium"
    if iv < 0.5:
        return "strong"
    return "suspiciously strong (check for leakage)"
