"""CSV -> WorkerRecord, fail-closed."""

from __future__ import annotations

import csv
import math
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator

from . import schema
from .contracts import WorkerRecord, money_to_paise


class SchemaError(ValueError):
    """The file does not match the featureset contract."""


class DataError(ValueError):
    """A row violates a value rule. Carries the row number, never the values."""


def _blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    if isinstance(value, str) and value.strip() in {"", "nan", "NaN", "NULL", "None"}:
        return True
    return False


def _parse_date(value: Any, field: str) -> date:
    if _blank(value):
        raise DataError(f"{field} is empty")
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError as exc:
        raise DataError(f"{field} is not an ISO date") from exc


def _parse_number(value: Any, field: str) -> float | None:
    if _blank(value):
        return None
    if isinstance(value, bool):
        raise DataError(f"{field} must be numeric")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise DataError(f"{field} must be numeric") from exc
    if math.isnan(num) or math.isinf(num):
        return None
    return num


def _parse_bool(value: Any) -> bool | None:
    if _blank(value):
        return None
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "1", "yes", "y", "t"}


def check_header(header: list[str] | tuple[str, ...]) -> None:
    expected = set(schema.columns())
    present = set(header)
    missing = [c for c in schema.columns() if c not in present]
    if missing:
        raise SchemaError(
            "input is missing featureset columns: " + ", ".join(sorted(missing)[:10])
        )
    unknown = [c for c in header if c not in expected]
    if unknown:
        raise SchemaError("unexpected columns: " + ", ".join(sorted(unknown)[:10]))


def parse_row(row: dict[str, Any]) -> WorkerRecord:
    missing = [f for f in schema.REQUIRED_FIELDS if f not in row or _blank(row.get(f))]
    if missing:
        raise DataError("required fields empty: " + ", ".join(sorted(missing)[:10]))

    currency = str(row["currency"]).strip().upper()
    if currency != "INR":
        raise DataError(f"unsupported currency: {currency}")

    loan = _parse_number(row["requested_loan_amount_inr"], "requested_loan_amount_inr")
    if loan is None or loan <= 0:
        raise DataError("requested_loan_amount_inr must be a positive amount")

    tenure = _parse_number(row["requested_tenure_days"], "requested_tenure_days")
    if tenure is None or tenure <= 0 or tenure != int(tenure):
        raise DataError("requested_tenure_days must be a positive whole number")

    features: dict[str, Any] = {}
    for name in schema.columns():
        if name in schema.DATE_FIELDS or name in {"requested_loan_amount_inr", "requested_tenure_days"}:
            continue
        if name in schema.TEXT_FIELDS:
            features[name] = None if _blank(row.get(name)) else str(row[name]).strip()
            continue
        if name in schema.BOOL_FIELDS:
            features[name] = _parse_bool(row.get(name))
            continue
        value = _parse_number(row.get(name), name)
        if name in schema.MONEY_FIELDS and value is not None:
            if name in schema.NON_NEGATIVE_MONEY_FIELDS and value < 0:
                raise DataError(f"{name} must not be negative")
            features[name] = money_to_paise(value)
        elif value is not None:
            features[name] = float(value)

    start = _parse_date(row["observation_start"], "observation_start")
    end = _parse_date(row["observation_end"], "observation_end")
    if end < start:
        raise DataError("observation_end precedes observation_start")

    return WorkerRecord(
        worker_id=str(row["worker_id"]).strip(),
        observation_start=start,
        observation_end=end,
        currency=currency,
        requested_loan_paise=money_to_paise(loan),
        requested_tenure_days=int(tenure),
        features=features,
    )


def load_csv(path: str | Path, limit: int | None = None) -> Iterator[WorkerRecord]:
    """Stream records. Raises SchemaError on a bad header, DataError on a bad row
    (the message names the field and row, never the values)."""
    with Path(path).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise SchemaError("input file has no header")
        check_header([f.strip() for f in reader.fieldnames])
        for index, row in enumerate(reader, start=2):
            try:
                yield parse_row({(k or "").strip(): v for k, v in row.items()})
            except DataError as exc:
                raise DataError(f"row {index}: {exc}") from exc
            if limit is not None and index - 1 >= limit:
                return
