"""GigWala supplementary credit-assessment engine.

Turns the Layer B worker feature set into an *evidence pack* for a credit
officer: affordability view, evidence grade, reason codes, an income-linked
repayment plan, and a canonical feature digest the ledger can anchor.

It does not approve, reject, price or issue a credit score. The bank or NBFC
makes every lending decision.
"""

from .contracts import AssessmentRecord, ReasonCode, WorkerRecord
from .engine import FEATURESET_VERSION, MODEL_VERSION, assess, assess_batch
from .policy import Policy

__all__ = [
    "AssessmentRecord",
    "ReasonCode",
    "WorkerRecord",
    "Policy",
    "assess",
    "assess_batch",
    "FEATURESET_VERSION",
    "MODEL_VERSION",
]
__version__ = "1.1.1"
