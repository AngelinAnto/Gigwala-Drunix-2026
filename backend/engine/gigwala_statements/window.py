"""The 3-month rule: statements must cover the three months before the loan request.

This is a correctness rule, not a preference. Before it existed, the aggregator
took the observation window from whatever the statements happened to cover — so a
worker who uploaded January statements in November would be assessed on ten-month
stale data and nobody would notice.

Now the window is anchored to the application date:

    window_end   = the date the loan was requested
    window_start = window_end minus 3 calendar months

and the supplied statements must cover that span. Short coverage is refused with
the exact dates that are missing, because "insufficient history" is useless to a
worker who has to go and fetch another statement.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta

from .canonical import Statement, StatementError

REQUIRED_MONTHS = 3
#: Statements are issued after month end, so a file ending a few days before the
#: application date is normal, not a defect. Seven days covers a month-end issue
#: lag without accepting a genuinely short file. This is an assumption about bank
#: behaviour, not a measured figure, and the lender may want to tighten it.
DEFAULT_TOLERANCE_DAYS = 7


def months_back(day: date, months: int) -> date:
    """Subtract calendar months, clamping the day to the target month's length."""
    year, month = day.year, day.month - months
    while month <= 0:
        month += 12
        year -= 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


@dataclass(frozen=True)
class RequiredWindow:
    application_date: date
    start: date
    end: date
    months: int = REQUIRED_MONTHS

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def describe(self) -> str:
        return (f"{self.months} months before {self.end.isoformat()} "
                f"({self.start.isoformat()} to {self.end.isoformat()}, {self.days} days)")


@dataclass(frozen=True)
class CoverageReport:
    status: str                  # COVERED | SHORT | STALE | NO_DATA
    window: RequiredWindow
    covered_start: date | None
    covered_end: date | None
    missing_days_at_start: int
    missing_days_at_end: int
    detail: str

    @property
    def ok(self) -> bool:
        return self.status == "COVERED"


def required_window(application_date: date, months: int = REQUIRED_MONTHS) -> RequiredWindow:
    return RequiredWindow(
        application_date=application_date,
        start=months_back(application_date, months),
        end=application_date,
        months=months,
    )


def check_coverage(
    statement: Statement,
    window: RequiredWindow,
    tolerance_days: int = DEFAULT_TOLERANCE_DAYS,
) -> CoverageReport:
    period = statement.period
    if period is None:
        return CoverageReport("NO_DATA", window, None, None, window.days, window.days,
                              "the statement contains no transactions")

    covered_start, covered_end = period
    missing_start = max(0, (covered_start - window.start).days)
    missing_end = max(0, (window.end - covered_end).days)

    if covered_end < window.start:
        return CoverageReport(
            "STALE", window, covered_start, covered_end, window.days, window.days,
            (f"statements end on {covered_end.isoformat()}, which is before the required "
             f"window starts on {window.start.isoformat()}"),
        )

    if missing_start > tolerance_days or missing_end > tolerance_days:
        parts = []
        if missing_start > tolerance_days:
            parts.append(f"{missing_start} days missing at the start "
                         f"(need {window.start.isoformat()}, have {covered_start.isoformat()})")
        if missing_end > tolerance_days:
            parts.append(f"{missing_end} days missing at the end "
                         f"(need {window.end.isoformat()}, have {covered_end.isoformat()})")
        return CoverageReport(
            "SHORT", window, covered_start, covered_end, missing_start, missing_end,
            "; ".join(parts),
        )

    return CoverageReport(
        "COVERED", window, covered_start, covered_end, missing_start, missing_end,
        f"statements cover {covered_start.isoformat()} to {covered_end.isoformat()}",
    )


def require_coverage(
    statement: Statement,
    window: RequiredWindow,
    tolerance_days: int = DEFAULT_TOLERANCE_DAYS,
) -> CoverageReport:
    report = check_coverage(statement, window, tolerance_days)
    if not report.ok:
        raise StatementError(
            f"statements do not cover the required window. {report.detail}. "
            f"GigWala needs {window.describe()}, counted back from the date the loan "
            f"was requested."
        )
    return report


def required_statements_note(application_date: date) -> str:
    """The sentence to put in front of a worker."""
    window = required_window(application_date)
    return (
        f"For a loan requested on {window.end.strftime('%d %b %Y')}, we need statements "
        f"covering {window.start.strftime('%d %b %Y')} to {window.end.strftime('%d %b %Y')} "
        f"({window.months} months)."
    )
