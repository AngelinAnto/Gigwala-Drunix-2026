"""A binned logistic scorecard, with a guard rail against fake labels."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .dataset import FEATURES, Matrix
from .labels import LabelContract
from .woe import Binner, fit_binner, information_values, iv_strength


class SyntheticLabelError(RuntimeError):
    """Raised when someone tries to train on a simulated label without saying so."""


@dataclass
class Scorecard:
    contract: LabelContract
    binners: dict[str, Binner]
    coefficients: dict[str, float]
    intercept: float
    medians: dict[str, float]
    n_train: int
    n_events: int
    version: str = "ml-scorecard/0.1.0"

    # -- scoring ---------------------------------------------------------
    def _design(self, matrix: Matrix) -> np.ndarray:
        cols = []
        for name in FEATURES:
            values = matrix.X[:, matrix.columns.index(name)]
            filled = np.where(np.isnan(values), self.medians[name], values)
            cols.append(self.binners[name].transform(filled))
        return np.column_stack(cols)

    def predict_proba(self, matrix: Matrix) -> np.ndarray:
        z = self.intercept + self._design(matrix) @ np.array(
            [self.coefficients[n] for n in FEATURES]
        )
        return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))

    # -- persistence -----------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "label_contract": {
                "name": self.contract.name,
                "event": self.contract.event,
                "provenance": self.contract.provenance,
                "is_synthetic": self.contract.is_synthetic,
            },
            "features": list(FEATURES),
            "intercept": self.intercept,
            "coefficients": self.coefficients,
            "medians": self.medians,
            "binners": {
                n: {"edges": b.edges, "woe": b.woe, "iv": b.iv,
                    "monotonic": b.monotonic, "counts": b.counts}
                for n, b in self.binners.items()
            },
            "n_train": self.n_train,
            "n_events": self.n_events,
        }

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")


def _fit_logistic(X: np.ndarray, y: np.ndarray, l2: float = 2.0,
                  iterations: int = 60) -> tuple[float, np.ndarray]:
    """Newton-Raphson (IRLS) with a ridge penalty. Deterministic, no randomness."""
    n, p = X.shape
    Xb = np.hstack([np.ones((n, 1)), X])
    w = np.zeros(p + 1)
    penalty = l2 * np.r_[0.0, np.ones(p)]

    for _ in range(iterations):
        z = np.clip(Xb @ w, -30, 30)
        mu = 1.0 / (1.0 + np.exp(-z))
        weights = np.clip(mu * (1 - mu), 1e-9, None)
        grad = Xb.T @ (y - mu) - penalty * w
        hess = (Xb * weights[:, None]).T @ Xb + np.diag(penalty + 1e-9)
        try:
            step = np.linalg.solve(hess, grad)
        except np.linalg.LinAlgError:
            break
        w = w + step
        if np.max(np.abs(step)) < 1e-9:
            break
    return float(w[0]), w[1:]


def train(
    matrix: Matrix,
    contract: LabelContract,
    *,
    allow_synthetic: bool = False,
    bins: int = 5,
) -> Scorecard:
    """Fit the scorecard.

    Refuses to run on a simulated label unless the caller says so explicitly.
    That single flag is the difference between a demo and a model someone might
    put in front of a credit committee.
    """
    if contract.is_synthetic and not allow_synthetic:
        raise SyntheticLabelError(
            f"label provenance is {contract.provenance}. Training on a simulated label "
            "produces a model that learns the simulator, not credit risk. Pass "
            "allow_synthetic=True only for pipeline development, and never report the "
            "resulting metrics as model performance."
        )
    if len(matrix) < 50:
        raise ValueError(f"need at least 50 rows to fit, got {len(matrix)}")
    if matrix.y.sum() < 10:
        raise ValueError(f"need at least 10 events to fit, got {int(matrix.y.sum())}")

    binners: dict[str, Binner] = {}
    medians: dict[str, float] = {}
    for name in FEATURES:
        values = matrix.X[:, matrix.columns.index(name)]
        medians[name] = float(np.nanmedian(values)) if not np.all(np.isnan(values)) else 0.0
        filled = np.where(np.isnan(values), medians[name], values)
        binners[name] = fit_binner(name, filled, matrix.y, bins=bins)

    card = Scorecard(contract=contract, binners=binners, coefficients={},
                     intercept=0.0, medians=medians,
                     n_train=len(matrix), n_events=int(matrix.y.sum()))
    design = card._design(matrix)
    intercept, coefs = _fit_logistic(design, matrix.y.astype(float))
    card.intercept = intercept
    card.coefficients = {n: float(c) for n, c in zip(FEATURES, coefs)}
    return card


def iv_report(card: Scorecard) -> list[dict[str, Any]]:
    ivs = information_values(card.binners)
    return [
        {
            "feature": name,
            "iv": ivs[name],
            "strength": iv_strength(ivs[name]),
            "monotonic": card.binners[name].monotonic,
            "coefficient": round(card.coefficients.get(name, 0.0), 4),
        }
        for name in sorted(ivs, key=lambda k: -ivs[k])
    ]
