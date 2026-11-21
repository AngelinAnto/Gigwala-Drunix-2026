"""Narration to category, with the evidence tier the engine will apply.

The single most important rule here is borrowed from the V2.1 pipeline and is
enforced, not documented:

    A bank-statement line, however clearly it names a platform, is a
    RULE_BASED classification. Rule-based income is PROBABLE, never
    INDEPENDENTLY_VERIFIED.

That means a bank statement alone cannot produce assessable income. Platform
payout statements can, because the platform is the counterparty and the record
is theirs. This module encodes the difference so nobody has to remember it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .canonical import (INDEPENDENTLY_VERIFIED, PROBABLE, WORKER_CONFIRMED)

# --- the 15 MECE buckets ------------------------------------------------
PLATFORM_PAYOUT = "PLATFORM_PAYOUT"
CUSTOMER_PAYMENT = "CUSTOMER_PAYMENT"
TIP = "TIP"
OTHER_WORK_INCOME = "OTHER_WORK_INCOME"
WORK_EXPENSE = "WORK_EXPENSE"
HOUSEHOLD_SPEND = "HOUSEHOLD_SPEND"
DEBT_REPAYMENT = "DEBT_REPAYMENT"
TRANSFER_OUT = "TRANSFER_OUT"
LOAN_DISBURSEMENT = "LOAN_DISBURSEMENT"
REFUND = "REFUND"
CASH_WITHDRAWAL = "CASH_WITHDRAWAL"
NON_INCOME_CREDIT = "NON_INCOME_CREDIT"
UNCLASSIFIED_WORK_CREDIT = "UNCLASSIFIED_WORK_CREDIT"
UNCLASSIFIED_OTHER_CREDIT = "UNCLASSIFIED_OTHER_CREDIT"
OTHER_DEBIT = "OTHER_DEBIT"

CATEGORIES = (
    PLATFORM_PAYOUT, CUSTOMER_PAYMENT, TIP, OTHER_WORK_INCOME,
    NON_INCOME_CREDIT, UNCLASSIFIED_WORK_CREDIT, UNCLASSIFIED_OTHER_CREDIT,
    WORK_EXPENSE, HOUSEHOLD_SPEND, DEBT_REPAYMENT, TRANSFER_OUT,
    LOAN_DISBURSEMENT, REFUND, CASH_WITHDRAWAL, OTHER_DEBIT,
)

INCOME_CATEGORIES = (PLATFORM_PAYOUT, CUSTOMER_PAYMENT, TIP, OTHER_WORK_INCOME)

# --- platforms ----------------------------------------------------------
PLATFORM_PATTERNS: tuple[tuple[str, str], ...] = (
    ("PLAT_SWIGGY", r"SWIGGY|INSTAMART"),
    ("PLAT_ZOMATO", r"ZOMATO|ETERNAL|HYPERPURE"),
    ("PLAT_UBER", r"UBER"),
    ("PLAT_OLA", r"\bOLA\b|OLACABS"),
    ("PLAT_RAPIDO", r"RAPIDO"),
    ("PLAT_BLINKIT", r"BLINKIT|GROFERS"),
    ("PLAT_ZEPTO", r"ZEPTO"),
    ("PLAT_BIGBASKET", r"BIGBASKET|BIG BASKET"),
    ("PLAT_URBANCOMPANY", r"URBAN ?COMPANY|URBANCLAP"),
    ("PLAT_PORTER", r"PORTER"),
    ("PLAT_DUNZO", r"DUNZO"),
    ("PLAT_AMAZONFLEX", r"AMAZON ?FLEX|AMZN ?FLEX"),
    ("PLAT_FLIPKART", r"FLIPKART|EKART"),
    ("PLAT_MEESHO", r"MEESHO"),
)

#: Platforms named in the narration. Matched first, so a known app wins.
GENERIC_PLATFORM_PATTERNS: tuple[tuple[str, str], ...] = (
    ("PLAT_GENERIC_RIDE", r"RIDE ?APP|DRIVER ?SETTLEMENT|CAB ?SETTLEMENT|RIDER ?PAY"),
    ("PLAT_GENERIC_FOOD", r"FOOD ?APP|PARTNER ?PAYOUT|DELIVERY ?(?:INCENTIVE|PAYOUT|SETTLEMENT)|RESTAURANT ?PARTNER"),
    ("PLAT_GENERIC_DELIVERY", r"COURIER ?SETTLEMENT|LOGISTICS ?PAYOUT|HYPERLOCAL ?PAYOUT"),
)

SETTLEMENT_WORDS = r"SETTLEMENT|PAYOUT|PAY OUT|EARNING|INCENTIVE|INCENT|BONUS|SURGE|TRIP ?PAY|DAILY ?PAY"
TIP_WORDS = r"\bTIP\b|TIPS|GRATUITY|TIP ?PAY"
CUSTOMER_WORDS = r"CUSTOMER|CUST ?PAY|ORDER ?PAY|COD|CASH ON DELIVERY"
WORK_EXPENSE_WORDS = (
    r"FUEL|PETROL|DIESEL|CNG|HPCL|IOCL|BPCL|SHELL|INDIAN ?OIL|FASTAG|TOLL|PARKING|"
    r"SERVICING|SERVICE|REPAIR|TYRE|PUNCTURE|VEHICLE|BIKE|TWO ?WHEELER|SPARE ?PART|"
    # a rider's kit: bought for the job, not for the household
    r"RAINCOAT|HELMET|UNIFORM|DELIVERY ?BAG|PHONE ?HOLDER|"
    # platform deductions: a cost of doing the work, so it reduces net earnings
    r"PENALTY|FEE ?ADJUST|PLATFORM ?FEE|COMMISSION"
)
HOUSEHOLD_WORDS = (
    r"GROCERY|KIRANA|BIGBASKET|DMART|RELIANCE ?FRESH|MORE ?RETAIL|RENT|ELECTRICITY|"
    r"BESCOM|MSEB|WATER ?BILL|GAS ?BOOKING|MEDICAL|PHARMA|HOSPITAL|DOCTOR|CLINIC|CONSULT|"
    r"SCHOOL|TUITION|MILK|AMUL|VEGETABLE|MEALS|LUNCH|DINNER|BREAKFAST|DHABA|TEA ?STALL|"
    r"HOTEL|RESTAURANT|SWEETS|CLOTHES|FESTIVAL|DONATION|TELECOM|RECHARGE|MOBILE|"
    r"BROADBAND|INTERNET|CABLE ?TV|PROVISION"
)
DEBT_WORDS = r"\bEMI\b|LOAN ?EMI|NACH ?DR|ECS ?DR|AUTO ?DEBIT|CREDIT ?CARD ?PAY|BAJAJ ?FIN|HDB ?FIN|TATA ?CAPITAL|MUTHOOT"
LOAN_DISB_WORDS = r"LOAN ?DISB|DISBURSEMENT|NBFC.*DISB|MICROLOAN.*DISB|KISAN.*CREDIT"
CHIT_WORDS = r"CHIT ?FUND|CHITTY|\bCHIT\b"
TRANSFER_OUT_WORDS = r"FAMILY|FAMOUT|SELF ?TRANSFER|P2P|IMPS.*OUT|NEFT.*OUT|HOME ?TRANSFER|\bMOM\b|\bMOTHER\b|\bDAD\b|\bFATHER\b|\bBROTHER\b|\bSISTER\b"
REFUND_WORDS = r"REFUND|REVERSAL|REVERSED|CHARGEBACK|FAILED.*CREDIT"
CASH_WORDS = r"\bATM\b|CASH ?WDL|WITHDRAWAL|CASH ?WITHDRAW"
NON_INCOME_WORDS = r"SALARY|REIMBURSEMENT|INSURANCE ?CLAIM|SUBSIDY|SCHOLARSHIP|GIFT|DIVIDEND|INTEREST ?CREDIT"


@dataclass(frozen=True)
class Classification:
    category: str
    confidence: float
    platform_id: str | None
    counterparty_token: str | None
    reason: str


def _matches(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


def detect_platform(narration: str) -> str | None:
    """A named app wins; otherwise fall back to a generic descriptor.

    `IMPS-RIDEAPP DRIVER SETTLEMENT` names no brand, but it is unambiguously
    platform work, and treating it as unclassified would lose the worker's
    income. The generic ids are deliberately explicit so a report can show how
    much income rests on an unnamed platform.
    """
    for platform_id, pattern in PLATFORM_PATTERNS:
        if _matches(pattern, narration):
            return platform_id
    for platform_id, pattern in GENERIC_PLATFORM_PATTERNS:
        if _matches(pattern, narration):
            return platform_id
    return None


def classify(narration: str, direction: str, source_record_type: str) -> Classification:
    """Rule-based classification. Confidence is a rule's own certainty, not a model's."""
    # Bank narrations glue words together with underscores and slashes, which
    # defeats word-boundary matching: `CUSTOMER_TIP` has no \b before TIP.
    # Normalising the separators to spaces fixes that once, for every rule.
    text = re.sub(r"[_/|]+", " ", narration or "")
    platform = detect_platform(text)
    is_credit = direction == "CREDIT"

    # --- credits ---------------------------------------------------------
    if is_credit:
        if _matches(REFUND_WORDS, text):
            return Classification(REFUND, 0.90, platform, None, "refund or reversal wording")
        if _matches(LOAN_DISB_WORDS, text):
            return Classification(LOAN_DISBURSEMENT, 0.92, None, None, "disbursement wording")
        if _matches(NON_INCOME_WORDS, text):
            return Classification(NON_INCOME_CREDIT, 0.80, platform, None, "non-work income wording")
        if _matches(TIP_WORDS, text):
            # A tip is a tip whether or not a platform is named in the line.
            return Classification(TIP, 0.85, platform,
                                  f"CP_{platform}" if platform else "CP_TIP",
                                  "tip wording")
        if platform and _matches(SETTLEMENT_WORDS, text):
            return Classification(PLATFORM_PAYOUT, 0.95, platform, f"CP_{platform}",
                                  "platform named with settlement wording")
        if platform:
            return Classification(PLATFORM_PAYOUT, 0.70, platform, f"CP_{platform}",
                                  "platform named, purpose inferred")
        if _matches(CUSTOMER_WORDS, text):
            return Classification(CUSTOMER_PAYMENT, 0.65, None, "CP_CUSTOMER", "customer payment wording")
        if _matches(TRANSFER_OUT_WORDS, text):
            return Classification(NON_INCOME_CREDIT, 0.75, None, "CP_FAMILY", "inward family transfer")
        return Classification(UNCLASSIFIED_OTHER_CREDIT, 0.30, None, None, "no rule matched")

    # --- debits ----------------------------------------------------------
    if _matches(CASH_WORDS, text):
        return Classification(CASH_WITHDRAWAL, 0.90, None, None, "cash withdrawal wording")
    if _matches(DEBT_WORDS, text):
        return Classification(DEBT_REPAYMENT, 0.90, None, "CP_LENDER", "EMI or auto-debit wording")
    if _matches(WORK_EXPENSE_WORDS, text):
        counterparty = ("CP_FUEL" if _matches(r"FUEL|PETROL|DIESEL|CNG", text)
                        else "CP_PLATFORM" if _matches(r"PENALTY|FEE ?ADJUST|COMMISSION", text)
                        else None)
        return Classification(WORK_EXPENSE, 0.85, None, counterparty,
                              "work cost: vehicle, kit or platform deduction")
    if _matches(CHIT_WORDS, text):
        # A chit contribution is a commitment, but not a loan repayment, so it is
        # left out of the debt bucket rather than inflating obligations.
        return Classification(OTHER_DEBIT, 0.80, None, None, "chit fund contribution")
    if _matches(HOUSEHOLD_WORDS, text):
        return Classification(HOUSEHOLD_SPEND, 0.80, None, None, "household spending wording")
    if _matches(TRANSFER_OUT_WORDS, text):
        return Classification(TRANSFER_OUT, 0.85, None, "CP_FAMOUT", "family transfer wording")
    return Classification(OTHER_DEBIT, 0.40, None, None, "no rule matched")


def evidence_tier(category: str, source_record_type: str) -> tuple[str, str]:
    """(verification_status, verification_evidence).

    This is the rule that decides whether a rupee counts as income.
    """
    if source_record_type == "PLATFORM_STATEMENT" and category in INCOME_CATEGORIES:
        return INDEPENDENTLY_VERIFIED, "platform statement issued by the paying platform"
    if source_record_type == "UPI_EXPORT" and category in INCOME_CATEGORIES:
        return WORKER_CONFIRMED, "upi export, not independently attested"
    if category in INCOME_CATEGORIES:
        return PROBABLE, "bank narration classified by rule; the payer did not attest it"
    return PROBABLE, "non-income or unclassified line"
