"""The orchestrator: one worker in, one evidence pack out.

Nothing here decides anything. The pack states what the verified cash flow
supports, how strong the evidence is, and why -- for a credit officer who makes
the call inside the lender's own policy.
"""

from __future__ import annotations

from datetime import date
from typing import Iterable, Sequence

from . import affordability as affordability_mod
from . import digest as digest_mod
from . import reasons as reasons_mod
from . import repayment as repayment_mod
from . import scorecard
from .contracts import AssessmentRecord, WorkerRecord
from .features import compute as compute_derived
from .policy import DEFAULT_POLICY, Policy

FEATURESET_VERSION = "layerB/v2.1"
MODEL_VERSION = "gigwala-gai/1.0.0"

DISCLAIMER = (
    "GigWala supplementary evidence pack. Not a credit decision, score, approval, "
    "rejection or eligibility verdict. The bank or NBFC makes every lending decision "
    "under its own policy."
)

ROUTING = (
    "PROCEED_TO_LENDER_UNDERWRITING",
    "MANUAL_REVIEW_RECOMMENDED",
    "MANUAL_REVIEW_REQUIRED_DATA_QUALITY",
    "INSUFFICIENT_EVIDENCE_MANUAL_REVIEW",
)


def evidence_grade(record: WorkerRecord, d, policy: Policy) -> str:
    """E1 strong .. E4 insufficient. A statement about the data, not the person."""
    if d.verified_income_30d_paise <= 0 or d.months_of_history < 1.0:
        return "E4"
    ivr = d.income_verification_rate
    if ivr is None:
        return "E4"
    dq = (record.text("data_quality_flag") or "").upper()
    unknown = d.unknown_transaction_share or 0.0
    if dq == "COMPLETE" and ivr >= 0.80 and d.months_of_history >= 3.0 and unknown <= 0.15:
        return "E1"
    if ivr >= policy.min_income_verification_rate and d.months_of_history >= 2.0:
        return "E2"
    if ivr >= 0.30:
        return "E3"
    return "E4"


def routing(grade: str, data_quality_flag: str | None, d) -> str:
    dq = (data_quality_flag or "").upper()
    if dq and dq != "COMPLETE":
        # Mirrors the upstream V2.1 gating: every non-COMPLETE coverage profile
        # goes to a human, without exception.
        return "MANUAL_REVIEW_REQUIRED_DATA_QUALITY"
    if "NO_VERIFIED_INCOME" in d.flags or grade == "E4":
        return "INSUFFICIENT_EVIDENCE_MANUAL_REVIEW"
    if grade == "E3":
        return "MANUAL_REVIEW_RECOMMENDED"
    return "PROCEED_TO_LENDER_UNDERWRITING"


def assess(
    record: WorkerRecord,
    policy: Policy | None = None,
    *,
    salt: str,
    as_of: str | None = None,
    include_repayment: bool = True,
) -> AssessmentRecord:
    policy = policy or DEFAULT_POLICY
    if not salt:
        raise ValueError("salt is required: an unsalted worker hash is reversible")

    d = compute_derived(record, policy)
    pillars, gai = scorecard.score(record, d, policy)
    aff = affordability_mod.compute(d, policy)
    grade = evidence_grade(record, d, policy)

    # The household-spend attribution is not observable per worker, so price
    # both ends and report the range. The default (sole earner) stays the
    # headline because overstating capacity is the worse error.
    band_per_capita = None
    if policy.report_attribution_range and policy.per_capita_attribution < policy.household_spend_attribution:
        d_pc = compute_derived(record, policy, attribution=policy.per_capita_attribution)
        aff_pc = affordability_mod.compute(d_pc, policy, attribution=policy.per_capita_attribution)
        band_per_capita = aff_pc.capacity_band

    flags = d.flags
    extra_codes: tuple[str, ...] = ()
    if band_per_capita is not None and band_per_capita != aff.capacity_band:
        flags = flags + ("BAND_SENSITIVE_TO_HOUSEHOLD_ATTRIBUTION",)
        extra_codes = ("HOUSEHOLD_ATTRIBUTION_SENSITIVE",)

    route = routing(grade, record.text("data_quality_flag"), d)
    codes = reasons_mod.build(d, aff.coverage_ratio, grade, policy, extra_codes=extra_codes)

    f_digest = digest_mod.feature_digest(record.features, FEATURESET_VERSION)
    w_hash = digest_mod.worker_hash(record.worker_id, salt)
    aid = digest_mod.assessment_id(f_digest, w_hash, policy.version, MODEL_VERSION)

    plan = (
        repayment_mod.build(d, record.requested_loan_paise, record.requested_tenure_days, policy)
        if include_repayment
        else None
    )

    stamp = as_of or f"{record.observation_end.isoformat()}T23:59:59+05:30"

    return AssessmentRecord(
        assessment_id=aid,
        worker_hash=w_hash,
        featureset_version=FEATURESET_VERSION,
        model_version=MODEL_VERSION,
        policy_version=policy.version,
        feature_digest=f_digest,
        observation_start=record.observation_start.isoformat(),
        observation_end=record.observation_end.isoformat(),
        requested_loan_paise=record.requested_loan_paise,
        requested_tenure_days=record.requested_tenure_days,
        pillars=pillars,
        gai=gai,
        capacity_band=aff.capacity_band,
        evidence_grade=grade,
        routing=route,
        flags=flags,
        reason_codes=codes,
        affordability=aff,
        repayment=plan,
        created_at=stamp,
        disclaimer=DISCLAIMER,
        capacity_band_per_capita=band_per_capita,
    )


def assess_batch(
    records: Iterable[WorkerRecord],
    policy: Policy | None = None,
    *,
    salt: str,
    as_of: str | None = None,
    include_repayment: bool = True,
) -> list[AssessmentRecord]:
    return [
        assess(
            r,
            policy,
            salt=salt,
            as_of=as_of,
            include_repayment=include_repayment,
        )
        for r in records
    ]
