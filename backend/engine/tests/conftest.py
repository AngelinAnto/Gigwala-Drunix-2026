import pathlib
import sys
from dataclasses import replace

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from gigwala_engine.contracts import WorkerRecord  # noqa: E402
from gigwala_engine.ingest import load_csv  # noqa: E402

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "workers_sample.csv"
SALT = "unit-test-salt-not-for-production"


@pytest.fixture
def records() -> list[WorkerRecord]:
    return list(load_csv(FIXTURE))


@pytest.fixture
def record(records) -> WorkerRecord:
    return records[0]


def with_features(rec: WorkerRecord, **updates) -> WorkerRecord:
    """Return a copy of a record with some features overridden (paise ints for money)."""
    features = dict(rec.features)
    features.update(updates)
    return replace(rec, features=features)


def zero_income_record(rec: WorkerRecord) -> WorkerRecord:
    return with_features(
        rec,
        verified_platform_income_30d_inr=0,
        verified_platform_income_90d_inr=0,
        verified_customer_payment_income_30d_inr=0,
        verified_customer_payment_income_90d_inr=0,
        verified_tips_30d_inr=0,
        verified_tips_90d_inr=0,
        other_verified_work_income_30d_inr=0,
        other_verified_work_income_90d_inr=0,
    )
