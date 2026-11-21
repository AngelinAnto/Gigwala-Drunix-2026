"""Policy parameters.

Every number in here is a *policy choice*, not a discovered fact. The defaults
are placeholders chosen so the engine runs end to end; the lender's risk and
compliance teams own the real values. `Policy.placeholders()` returns the list
that must be ratified before any production use.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

POLICY_VERSION = "policy/v1.1.0"


@dataclass(frozen=True)
class PillarWeights:
    earnings_capacity: float = 0.30
    income_regularity: float = 0.25
    stability_concentration: float = 0.15
    commitment_capacity: float = 0.30

    def total(self) -> float:
        return (
            self.earnings_capacity
            + self.income_regularity
            + self.stability_concentration
            + self.commitment_capacity
        )


@dataclass(frozen=True)
class Policy:
    version: str = POLICY_VERSION

    # --- evidence basis -------------------------------------------------
    # "verified_only": only INDEPENDENTLY_VERIFIED streams count toward
    # assessable income. Worker-confirmed and probable streams never do.
    income_basis: str = "verified_only"
    min_income_verification_rate: float = 0.60
    min_months_history: float = 2.0
    max_unknown_transaction_share: float = 0.25

    # --- affordability (PLACEHOLDER: lender sets) -----------------------
    min_buffer_share_of_income: float = 0.20
    dti_ceiling: float = 0.45
    # Share of the household's essential spend charged against THIS worker's
    # income. 1.0 assumes a single earner -- the conservative end, and the
    # default, because overstating capacity is the worse error.
    household_spend_attribution: float = 1.0
    # The other bound, derived from HCES 2023-24 (see hces_attribution.json and
    # scripts/derive_hces_attribution.py): the multiplier-weighted median of
    # 1 / household size across 261,953 households. Sourced, not guessed.
    per_capita_attribution: float = 0.3277
    report_attribution_range: bool = True

    # --- repayment design (PLACEHOLDER: lender sets) --------------------
    deduction_cap_pct_of_inflow: float = 0.15
    zero_income_weeks_extend_tenure: bool = True
    shortfall_capitalises: bool = False
    max_tenure_extension_weeks: int = 26

    # --- scoring --------------------------------------------------------
    pillar_weights: PillarWeights = field(default_factory=PillarWeights)

    # --- validation -----------------------------------------------------
    swap_rate: float = 0.50

    def __post_init__(self) -> None:
        if self.income_basis != "verified_only":
            raise ValueError("income_basis must be 'verified_only' in this release")
        if not 0.0 < self.dti_ceiling <= 1.0:
            raise ValueError("dti_ceiling must be in (0, 1]")
        if not 0.0 < self.deduction_cap_pct_of_inflow <= 1.0:
            raise ValueError("deduction_cap_pct_of_inflow must be in (0, 1]")
        if not 0.0 <= self.min_buffer_share_of_income < 1.0:
            raise ValueError("min_buffer_share_of_income must be in [0, 1)")
        if not 0.0 < self.household_spend_attribution <= 1.0:
            raise ValueError("household_spend_attribution must be in (0, 1]")
        if not 0.0 < self.per_capita_attribution <= self.household_spend_attribution:
            raise ValueError(
                "per_capita_attribution must be in (0, household_spend_attribution]"
            )
        if not 0.0 < self.swap_rate < 1.0:
            raise ValueError("swap_rate must be in (0, 1)")
        total = self.pillar_weights.total()
        if abs(total - 1.0) > 1e-9:
            raise ValueError(f"pillar weights must sum to 1.0, got {total}")

    # -- serialisation ---------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Policy":
        data = dict(data)
        pw = data.pop("pillar_weights", None)
        if isinstance(pw, dict):
            pw = PillarWeights(**pw)
        return cls(pillar_weights=pw or PillarWeights(), **data)

    @classmethod
    def from_json_file(cls, path: str | Path) -> "Policy":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def save(self, path: str | Path) -> None:
        Path(path).write_text(self.to_json() + "\n", encoding="utf-8")

    @staticmethod
    def placeholders() -> list[str]:
        """Values a human must ratify before this is used on real workers."""
        return [
            "min_buffer_share_of_income",
            "dti_ceiling",
            "deduction_cap_pct_of_inflow",
            "min_income_verification_rate",
            "min_months_history",
            "max_unknown_transaction_share",
            "household_spend_attribution",
            "max_tenure_extension_weeks",
            "pillar_weights",
            "swap_rate",
        ]


DEFAULT_POLICY = Policy()
