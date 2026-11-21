"""Immutable value objects passed between engine stages."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Mapping

PAISE = 100


def money_to_paise(inr: float | None) -> int | None:
    if inr is None:
        return None
    return int(round(float(inr) * PAISE))


def paise_to_inr(paise: int | None) -> float | None:
    if paise is None:
        return None
    return round(paise / PAISE, 2)


def _r(value: float | None, nd: int = 2) -> float | None:
    if value is None:
        return None
    return round(float(value), nd)


@dataclass(frozen=True)
class WorkerRecord:
    """One worker's Layer B feature row.

    Money features are stored as integer paise. No raw identifiers beyond
    `worker_id` are retained, and `worker_id` never reaches the ledger payload.
    """

    worker_id: str
    observation_start: date
    observation_end: date
    currency: str
    requested_loan_paise: int
    requested_tenure_days: int
    features: Mapping[str, Any]

    def money(self, name: str) -> int | None:
        v = self.features.get(name)
        return v if isinstance(v, int) and not isinstance(v, bool) else None

    def num(self, name: str) -> float | None:
        v = self.features.get(name)
        if v is None or isinstance(v, bool):
            return None
        if isinstance(v, (int, float)):
            return float(v)
        return None

    def text(self, name: str) -> str | None:
        v = self.features.get(name)
        return v if isinstance(v, str) else None


@dataclass(frozen=True)
class ReasonCode:
    code: str
    worker_text: str
    lender_text: str
    severity: str  # "info" | "watch" | "material"


@dataclass(frozen=True)
class PillarScore:
    name: str
    points: float | None
    weight: float
    components: tuple[tuple[str, float | None], ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def available(self) -> bool:
        return self.points is not None


@dataclass(frozen=True)
class Affordability:
    conservative_monthly_income_paise: int
    monthly_income_from_90d_paise: int
    essential_outflow_30d_paise: int
    existing_obligations_30d_paise: int
    disposable_30d_paise: int
    buffer_reserve_paise: int
    max_sustainable_instalment_paise: int
    proposed_instalment_paise: int
    coverage_ratio: float | None
    obligation_ratio: float | None
    capacity_band: str
    attribution_used: float = 1.0


@dataclass(frozen=True)
class RepaymentWeek:
    week: int
    projected_inflow_paise: int
    deduction_paise: int
    outstanding_after_paise: int
    shortfall_carried_paise: int


@dataclass(frozen=True)
class ScenarioSummary:
    label: str
    inflow_multiplier: float
    weeks_to_clear: int | None
    total_deducted_paise: int
    max_deduction_share: float
    zero_income_weeks: int


@dataclass(frozen=True)
class RepaymentPlan:
    principal_paise: int
    tenure_weeks: int
    deduction_cap_pct: float
    projected_weekly_inflow_paise: int
    weeks: tuple[RepaymentWeek, ...]
    scenarios: tuple[ScenarioSummary, ...]
    assumptions: tuple[str, ...]


@dataclass(frozen=True)
class AssessmentRecord:
    """The evidence pack. Never a decision."""

    assessment_id: str
    worker_hash: str
    featureset_version: str
    model_version: str
    policy_version: str
    feature_digest: str
    observation_start: str
    observation_end: str
    requested_loan_paise: int
    requested_tenure_days: int
    pillars: tuple[PillarScore, ...]
    gai: float | None
    capacity_band: str
    evidence_grade: str
    routing: str
    flags: tuple[str, ...]
    reason_codes: tuple[ReasonCode, ...]
    affordability: Affordability
    repayment: RepaymentPlan | None
    created_at: str
    disclaimer: str
    capacity_band_per_capita: str | None = None

    # -- on-chain payload: no PII, no raw features ------------------------
    def to_payload(self) -> dict[str, Any]:
        return {
            "assessment_id": self.assessment_id,
            "worker_hash": self.worker_hash,
            "featureset_version": self.featureset_version,
            "model_version": self.model_version,
            "policy_version": self.policy_version,
            "feature_digest": self.feature_digest,
            "observation_start": self.observation_start,
            "observation_end": self.observation_end,
            "requested_loan_paise": self.requested_loan_paise,
            "requested_tenure_days": self.requested_tenure_days,
            "gai": _r(self.gai, 2),
            "capacity_band": self.capacity_band,
            "capacity_band_per_capita": self.capacity_band_per_capita,
            "evidence_grade": self.evidence_grade,
            "routing": self.routing,
            "flags": list(self.flags),
            "reason_codes": [r.code for r in self.reason_codes],
            "affordability": {
                "conservative_monthly_income_paise": self.affordability.conservative_monthly_income_paise,
                "disposable_30d_paise": self.affordability.disposable_30d_paise,
                "max_sustainable_instalment_paise": self.affordability.max_sustainable_instalment_paise,
                "proposed_instalment_paise": self.affordability.proposed_instalment_paise,
                "coverage_ratio": _r(self.affordability.coverage_ratio, 4),
                "capacity_band": self.affordability.capacity_band,
            },
            "created_at": self.created_at,
        }

    # -- the exact shape the chaincode accepts (camelCase, closed set) ----
    def to_chaincode_input(self) -> dict[str, Any]:
        """Keys here must match AssessmentInput in chaincode/assessment_registry.go
        exactly: the contract rejects unknown fields."""
        return {
            "assessmentId": self.assessment_id,
            "workerHash": self.worker_hash,
            "featureSetVersion": self.featureset_version,
            "modelVersion": self.model_version,
            "policyVersion": self.policy_version,
            "featureDigest": self.feature_digest,
            "observationStart": self.observation_start,
            "observationEnd": self.observation_end,
            "requestedLoanPaise": str(self.requested_loan_paise),
            "requestedTenureDays": self.requested_tenure_days,
            "gaiThousandths": int(round((self.gai if self.gai is not None else 0.0) * 1000)),
            "affordabilityBand": self.capacity_band,
            "capacityBandPerCapita": self.capacity_band_per_capita or self.capacity_band,
            "evidenceGrade": self.evidence_grade,
            "routing": self.routing,
            "flags": list(self.flags),
            "reasonCodes": [r.code for r in self.reason_codes],
            "createdAt": self.created_at,
        }

    # -- analyst-facing row: includes the (synthetic) worker id ----------
    def to_row(self) -> dict[str, Any]:
        a = self.affordability
        row = {
            "assessment_id": self.assessment_id,
            "worker_id": None,  # filled by the batch runner
            "worker_hash": self.worker_hash,
            "observation_start": self.observation_start,
            "observation_end": self.observation_end,
            "requested_loan_inr": paise_to_inr(self.requested_loan_paise),
            "requested_tenure_days": self.requested_tenure_days,
            "gai_0_100": _r(self.gai, 2),
            "capacity_band": self.capacity_band,
            "capacity_band_per_capita": self.capacity_band_per_capita,
            "evidence_grade": self.evidence_grade,
            "routing": self.routing,
            "conservative_monthly_income_inr": paise_to_inr(a.conservative_monthly_income_paise),
            "essential_outflow_inr": paise_to_inr(a.essential_outflow_30d_paise),
            "existing_obligations_inr": paise_to_inr(a.existing_obligations_30d_paise),
            "disposable_inr": paise_to_inr(a.disposable_30d_paise),
            "buffer_reserve_inr": paise_to_inr(a.buffer_reserve_paise),
            "max_sustainable_instalment_inr": paise_to_inr(a.max_sustainable_instalment_paise),
            "proposed_instalment_inr": paise_to_inr(a.proposed_instalment_paise),
            "coverage_ratio": _r(a.coverage_ratio, 4),
            "obligation_ratio": _r(a.obligation_ratio, 4),
            "feature_digest": self.feature_digest,
            "flags": "|".join(self.flags),
            "reason_codes": "|".join(r.code for r in self.reason_codes),
            "disclaimer": self.disclaimer,
        }
        for p in self.pillars:
            row[f"pillar_{p.name}"] = _r(p.points, 2)
        return row
