import pathlib

import pytest

from gigwala_engine import schema
from gigwala_engine.ingest import DataError, SchemaError, load_csv, parse_row

from .conftest import FIXTURE


def test_fixture_loads(records):
    assert len(records) == 5
    assert all(r.currency == "INR" for r in records)


def test_money_is_stored_as_integer_paise(records):
    rec = records[0]
    value = rec.money("verified_platform_income_30d_inr")
    assert isinstance(value, int) and not isinstance(value, bool)
    assert rec.requested_loan_paise > 0
    assert rec.requested_loan_paise % 1 == 0


def test_missing_column_is_a_schema_error(tmp_path):
    header = list(schema.columns())
    kept = [c for c in header if c != "verified_tips_30d_inr"]
    path = tmp_path / "broken.csv"
    path.write_text(",".join(kept) + "\n" + ",".join("0" for _ in kept) + "\n", encoding="utf-8")
    with pytest.raises(SchemaError, match="verified_tips_30d_inr"):
        list(load_csv(path))


def test_unexpected_column_is_rejected(tmp_path):
    header = list(schema.columns())
    path = tmp_path / "extra.csv"
    path.write_text(
        ",".join(header + ["synthetic_risk_tier"]) + "\n" + ",".join("0" for _ in header + ["x"]) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(SchemaError, match="unexpected columns"):
        list(load_csv(path))


def _row(records):
    rec = records[0]
    base = {c: "" for c in schema.columns()}
    base.update(
        {
            "worker_id": rec.worker_id,
            "observation_start": rec.observation_start.isoformat(),
            "observation_end": rec.observation_end.isoformat(),
            "currency": "INR",
            "requested_loan_amount_inr": "7500",
            "requested_tenure_days": "45",
            "verified_platform_income_30d_inr": "10000",
            "verified_platform_income_90d_inr": "30000",
            "verified_customer_payment_income_30d_inr": "0",
            "verified_customer_payment_income_90d_inr": "0",
            "verified_tips_30d_inr": "0",
            "verified_tips_90d_inr": "0",
            "other_verified_work_income_30d_inr": "0",
            "other_verified_work_income_90d_inr": "0",
            "verified_work_expenses_30d_inr": "1000",
            "observed_essential_household_spend_30d_inr": "5000",
            "verified_debt_repayments_30d_inr": "0",
            "active_income_days_30d": "20",
            "active_weeks_90d": "10",
            "months_of_history": "3",
            "data_quality_flag": "COMPLETE",
        }
    )
    return base


def test_parse_row_happy_path(records):
    rec = parse_row(_row(records))
    assert rec.requested_loan_paise == 750000
    assert rec.requested_tenure_days == 45


@pytest.mark.parametrize(
    "field,value",
    [
        ("requested_loan_amount_inr", "-100"),
        ("requested_loan_amount_inr", "0"),
        ("requested_tenure_days", "45.5"),
        ("currency", "USD"),
        ("verified_platform_income_30d_inr", "-1"),
        ("observation_end", "2026-01-01"),
    ],
)
def test_parse_row_rejects_bad_values(records, field, value):
    row = _row(records)
    row[field] = value
    with pytest.raises(DataError):
        parse_row(row)


def test_parse_row_rejects_missing_required_field(records):
    row = _row(records)
    row["data_quality_flag"] = ""
    with pytest.raises(DataError, match="data_quality_flag"):
        parse_row(row)


def test_blank_optional_numbers_become_none(records):
    row = _row(records)
    row["weekly_income_cv_90d"] = ""
    rec = parse_row(row)
    assert rec.num("weekly_income_cv_90d") is None


def test_error_messages_name_fields_not_values(tmp_path):
    path = tmp_path / "bad.csv"
    header = list(schema.columns())
    values = ["0"] * len(header)
    values[header.index("worker_id")] = "GW_SECRET_ACCOUNT_123"
    values[header.index("currency")] = "INR"
    values[header.index("observation_start")] = "2026-08-22"
    values[header.index("observation_end")] = "2026-11-19"
    values[header.index("requested_loan_amount_inr")] = "-5"
    path.write_text(",".join(header) + "\n" + ",".join(values) + "\n", encoding="utf-8")
    with pytest.raises(DataError) as exc:
        list(load_csv(path))
    assert "requested_loan_amount_inr" in str(exc.value)
    assert "GW_SECRET_ACCOUNT_123" not in str(exc.value)


def test_synthetic_label_columns_are_blocked_from_scoring():
    with pytest.raises(ValueError, match="synthetic label"):
        schema.assert_no_leakage({"worker_id", "synthetic_risk_tier"})
    schema.assert_no_leakage({"worker_id", "active_income_days_30d"})
