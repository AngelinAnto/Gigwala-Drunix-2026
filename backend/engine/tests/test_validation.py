import pytest

from gigwala_engine.validation import _auc, _deciles, _window_check

from .conftest import FIXTURE
from gigwala_engine.ingest import load_csv


def test_auc_perfect_separation():
    assert _auc([1, 1, 0, 0], [0.9, 0.8, 0.2, 0.1]) == pytest.approx(1.0)


def test_auc_reversed_separation():
    assert _auc([1, 1, 0, 0], [0.1, 0.2, 0.8, 0.9]) == pytest.approx(0.0)


def test_auc_with_all_ties_is_a_coin_flip():
    assert _auc([1, 0, 1, 0], [0.5, 0.5, 0.5, 0.5]) == pytest.approx(0.5)


def test_auc_needs_both_classes():
    assert _auc([1, 1], [0.9, 0.8]) is None


def test_deciles_are_ordered_by_risk():
    scores = [float(i) for i in range(100)]
    labels = [1 if i >= 80 else 0 for i in range(100)]
    buckets = _deciles(scores, labels, buckets=10)
    assert len(buckets) == 10
    assert buckets[0]["observed_high_stress_rate"] >= buckets[-1]["observed_high_stress_rate"]


def test_single_window_is_reported_as_no_time_split():
    records = list(load_csv(FIXTURE))
    report = _window_check(records)
    assert report["distinct_observation_windows"] == 1
    assert report["time_split_possible"] is False
    assert report["verdict"] == "CROSS_SECTIONAL_ONLY_NO_TIME_SPLIT"
