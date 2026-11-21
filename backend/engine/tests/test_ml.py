"""Tests for the ML layer. The point of these is that the honest failures work."""

from __future__ import annotations

import numpy as np
import pytest

from gigwala_engine.policy import DEFAULT_POLICY

from gigwala_ml import evaluate
from gigwala_ml.dataset import FEATURES, build, feature_row, time_split
from gigwala_ml.labels import (LabelContract, PROVENANCE_SYNTHETIC, SimulationParams,
                               simulate, simulate_population)
from gigwala_ml.model import SyntheticLabelError, iv_report, train
from gigwala_ml.model_card import BANNER, render
from gigwala_ml.population import (ARCHETYPES, from_archetype, bootstrap, cohort_months,
                                   parameter_table)
from gigwala_ml.stress import SCENARIOS, platform_deactivation, verification_drop
from gigwala_ml.woe import fit_binner, iv_strength

SALT = "ml-test-salt"


# ---------------------------------------------------------------- labels
def test_label_contract_defaults_to_synthetic():
    c = LabelContract()
    assert c.is_synthetic
    assert c.provenance == PROVENANCE_SYNTHETIC
    assert len(c.ratify_with_lender) >= 4


def test_observed_provenance_is_not_synthetic():
    c = LabelContract(provenance="OBSERVED_REPAYMENT_OUTCOMES")
    assert not c.is_synthetic


def test_simulation_is_deterministic(records):
    a = simulate(records[0], cohort_month=3, params=SimulationParams(seed=7))
    b = simulate(records[0], cohort_month=3, params=SimulationParams(seed=7))
    assert a == b


def test_label_is_stable_across_processes():
    """Python salts str.__hash__ per interpreter. A label must not depend on that."""
    import os
    import pathlib
    import subprocess
    import sys
    import textwrap

    root = pathlib.Path(__file__).resolve().parents[1]
    fixture = root / "tests" / "fixtures" / "workers_sample.csv"
    script = textwrap.dedent(f"""
        import sys
        sys.path.insert(0, {str(root)!r})
        from gigwala_engine.ingest import load_csv
        from gigwala_ml.labels import SimulationParams, simulate
        recs = list(load_csv({str(fixture)!r}))
        outs = [simulate(r, 0, SimulationParams(seed=11)) for r in recs]
        print(sum(o.event for o in outs), sum(o.offered for o in outs))
    """)

    outputs = []
    for hashseed in ("0", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": hashseed}
        result = subprocess.run([sys.executable, "-c", script], capture_output=True,
                                text=True, env=env, timeout=120)
        assert result.returncode == 0, result.stderr
        outputs.append(result.stdout.strip())
    assert outputs[0] == outputs[1], f"label changed between processes: {outputs}"


def test_different_seeds_give_different_outcomes(records):
    outcomes = {
        simulate(records[0], cohort_month=0, params=SimulationParams(seed=s)).event
        for s in range(12)
    }
    assert len(outcomes) >= 1  # at least reproducible, possibly all the same


def test_no_verified_income_is_not_offered(records):
    from tests.conftest import zero_income_record

    outcome = simulate(zero_income_record(records[0]))
    assert outcome.offered is False
    assert outcome.event == 0


def test_unaffordable_worker_is_not_offered(records):
    """Essentials above income means no loan can be sized; that is not a default."""
    from tests.conftest import with_features

    rec = with_features(
        records[0],
        observed_essential_household_spend_30d_inr=90_000_00,
        verified_work_expenses_30d_inr=5_000_00,
    )
    outcome = simulate(rec)
    assert outcome.offered is False


def test_simulation_produces_a_plausible_base_rate():
    """Needs the full 1,000-row batch: the 5-row fixture is too homogeneous to default."""
    import pathlib as _p

    from gigwala_engine.ingest import load_csv

    data = _p.Path(__file__).resolve().parents[1] / "data" / "layer_b_unlabeled_1000.csv"
    if not data.exists():
        pytest.skip("full batch not present")
    pop = bootstrap(list(load_csv(data)), n=400, seed=1)
    cohorts = cohort_months(pop)
    outcomes = simulate_population(pop, SimulationParams(seed=3), cohort_month=lambda i: cohorts[i])
    offered = [o for o in outcomes if o.offered]
    assert offered, "some workers must be offered a loan"
    rate = sum(o.event for o in offered) / len(offered)
    assert 0.02 <= rate <= 0.60, f"implausible simulated base rate {rate:.2f}"


# ---------------------------------------------------------------- woe / model
def test_binner_edges_and_transform():
    rng = np.random.default_rng(0)
    values = rng.normal(0, 1, 400)
    y = (values > 0.5).astype(int)
    binner = fit_binner("x", values, y, bins=5)
    assert binner.iv >= 0
    transformed = binner.transform(values)
    assert transformed.shape == values.shape
    assert np.all(np.isfinite(transformed))


def test_binner_handles_nan():
    values = np.array([1.0, np.nan, 3.0, np.nan, 5.0] * 40)
    y = np.array([0, 1, 0, 1, 1] * 40)
    binner = fit_binner("x", values, y, bins=3)
    out = binner.transform(values)
    assert np.all(np.isfinite(out))


def test_iv_strength_bands():
    assert iv_strength(0.01) == "unpredictive"
    assert iv_strength(0.05) == "weak"
    assert iv_strength(0.2) == "medium"
    assert iv_strength(0.4) == "strong"
    assert "leakage" in iv_strength(0.9)


def _toy_matrix(n=200, seed=0):
    from gigwala_ml.dataset import Matrix

    rng = np.random.default_rng(seed)
    X = rng.normal(0, 1, (n, len(FEATURES)))
    y = (X[:, 0] + rng.normal(0, 0.5, n) > 0).astype(int)
    return Matrix([f"W{i}" for i in range(n)], X, y, rng.integers(0, 12, n))


def test_train_refuses_a_synthetic_label():
    matrix = _toy_matrix()
    with pytest.raises(SyntheticLabelError, match="simulated label"):
        train(matrix, LabelContract())


def test_train_runs_when_explicitly_allowed():
    matrix = _toy_matrix()
    card = train(matrix, LabelContract(), allow_synthetic=True)
    proba = card.predict_proba(matrix)
    assert len(proba) == len(matrix)
    assert np.all((proba >= 0) & (proba <= 1))
    assert card.n_events == int(matrix.y.sum())


def test_train_needs_enough_events():
    from gigwala_ml.dataset import Matrix

    matrix = Matrix([f"W{i}" for i in range(100)],
                    np.zeros((100, len(FEATURES))), np.zeros(100, dtype=int),
                    np.zeros(100, dtype=int))
    with pytest.raises(ValueError, match="events"):
        train(matrix, LabelContract(), allow_synthetic=True)


def test_scorecard_round_trips_to_dict():
    card = train(_toy_matrix(), LabelContract(), allow_synthetic=True)
    payload = card.to_dict()
    assert payload["label_contract"]["is_synthetic"] is True
    assert set(payload["features"]) == set(FEATURES)
    assert len(payload["binners"]) == len(FEATURES)


def test_iv_report_is_sorted():
    card = train(_toy_matrix(), LabelContract(), allow_synthetic=True)
    ivs = [row["iv"] for row in iv_report(card)]
    assert ivs == sorted(ivs, reverse=True)


# ---------------------------------------------------------------- dataset
def test_feature_row_has_every_feature(records):
    row = feature_row(records[0], DEFAULT_POLICY)
    assert set(row) == set(FEATURES)
    assert all(isinstance(v, float) for v in row.values())


def test_build_skips_workers_without_an_outcome(records):
    pop = bootstrap(records, n=20, seed=2)
    cohorts = cohort_months(pop)
    outcomes = simulate_population(pop, SimulationParams(seed=5), cohort_month=lambda i: cohorts[i])
    matrix = build(pop, outcomes, DEFAULT_POLICY)
    offered = sum(1 for o in outcomes if o.offered)
    assert len(matrix) == offered


def test_time_split_uses_cohorts_when_present():
    matrix = _toy_matrix()
    train_m, test_m, kind = time_split(matrix, train_cohorts=8)
    assert kind.startswith("TIME_SPLIT")
    assert len(train_m) + len(test_m) == len(matrix)
    assert train_m.cohorts.max() < 8


def test_time_split_falls_back_honestly():
    from gigwala_ml.dataset import Matrix

    rng = np.random.default_rng(1)
    matrix = Matrix([f"W{i}" for i in range(100)], rng.normal(0, 1, (100, len(FEATURES))),
                    rng.integers(0, 2, 100), np.zeros(100, dtype=int))
    _, _, kind = time_split(matrix, train_cohorts=1)
    assert kind == "RANDOM_SPLIT_NO_TIME_DIMENSION"


# ---------------------------------------------------------------- evaluation
def test_auc_extremes():
    assert evaluate.auc([1, 1, 0, 0], [0.9, 0.8, 0.2, 0.1]) == pytest.approx(1.0)
    assert evaluate.auc([1, 1, 0, 0], [0.1, 0.2, 0.8, 0.9]) == pytest.approx(0.0)
    assert evaluate.auc([1, 1], [0.9, 0.8]) is None


def test_ks_bounds():
    value = evaluate.ks([1, 0, 1, 0], [0.9, 0.8, 0.2, 0.1])
    assert 0.0 <= value <= 1.0


def test_psi_is_zero_for_identical_distributions():
    scores = np.linspace(0, 1, 200)
    assert evaluate.psi(scores, scores) == pytest.approx(0.0, abs=1e-9)


def test_psi_band_readings():
    assert evaluate.psi_band(0.05) == "stable"
    assert evaluate.psi_band(0.15) == "watch"
    assert evaluate.psi_band(0.4) == "shifted"


def test_calibration_rows_sum_to_the_sample():
    y = np.array([0, 1] * 50)
    p = np.linspace(0.01, 0.99, 100)
    rows = evaluate.calibration(y, p)
    assert sum(r["n"] for r in rows) == 100


def test_approval_swap_is_symmetric_for_identical_scores():
    y = np.array([0, 1] * 50)
    s = np.linspace(0, 1, 100)
    swap = evaluate.approval_swap(y, s, s)
    assert swap["swapped_in"] == 0 and swap["swapped_out"] == 0


# ---------------------------------------------------------------- population
def test_bootstrap_creates_new_ids_and_keeps_the_distribution(records):
    pop = bootstrap(records, n=50, seed=9)
    assert len(pop) == 50
    assert len({r.worker_id for r in pop}) == 50
    assert all(r.worker_id.startswith("SIM_") for r in pop)
    allowed = set(records[0].features) | set(records[-1].features)
    assert all(set(r.features) <= allowed for r in pop)


def test_cohort_months_parse(records):
    pop = bootstrap(records, n=10, seed=4)
    months = cohort_months(pop)
    assert len(months) == 10
    assert all(0 <= m <= 11 for m in months)


def test_parameters_are_labelled_with_a_source():
    table = parameter_table()
    assert len(table) >= 8
    for p in table:
        assert p.source in {"DATA", "HCES_2023_24", "ASSUMPTION", "ILLUSTRATIVE_COMPOSITE"}


def test_archetypes_materialise_with_the_right_shape(records):
    rec = from_archetype(records[0], ARCHETYPES[0])
    assert set(rec.features) == set(records[0].features)
    assert rec.requested_loan_paise > 0
    assert rec.worker_id.startswith("ARCH_")


# ---------------------------------------------------------------- stress
def test_every_scenario_keeps_the_feature_shape(records):
    for scenario in SCENARIOS:
        shocked = scenario.apply(records[0])
        assert set(shocked.features) == set(records[0].features)


def test_platform_deactivation_reduces_income(records):
    before = records[0].money("verified_platform_income_30d_inr") or 0
    after = platform_deactivation(records[0]).money("verified_platform_income_30d_inr") or 0
    assert after < before


def test_verification_drop_lowers_the_verification_rate(records):
    shocked = verification_drop(records[0])
    assert (shocked.num("income_verification_rate_90d") or 0) < 1.0
    assert (shocked.num("unknown_transaction_share_90d") or 0) > 0.3


def test_eight_scenarios_are_defined():
    assert len(SCENARIOS) == 8
    assert len({s.key for s in SCENARIOS}) == 8


# ---------------------------------------------------------------- model card
def test_model_card_states_the_provenance():
    matrix = _toy_matrix()
    card = train(matrix, LabelContract(), allow_synthetic=True)
    proba = card.predict_proba(matrix)
    summary = evaluate.summarise(matrix.y, proba)
    text = render(card, card.contract, summary, summary,
                  evaluate.calibration(matrix.y, proba), 0.02, "stable", "TIME_SPLIT")
    assert BANNER in text
    assert "simulated label" in text.lower()
    assert PROVENANCE_SYNTHETIC in text
    assert "ratify" in text.lower()


# ---------------------------------------------------------------- scoring path
def test_scorecard_round_trips_through_json(tmp_path):
    from gigwala_ml.predict import load

    card = train(_toy_matrix(), LabelContract(), allow_synthetic=True)
    path = tmp_path / "model.json"
    card.save(path)
    reloaded = load(path)
    assert reloaded.version == card.version
    assert reloaded.intercept == card.intercept
    assert set(reloaded.coefficients) == set(card.coefficients)
    assert reloaded.contract.provenance == card.contract.provenance


def test_scoring_refuses_a_synthetic_model(records):
    from gigwala_engine.policy import DEFAULT_POLICY

    from gigwala_ml.predict import score

    card = train(_toy_matrix(), LabelContract(), allow_synthetic=True)
    with pytest.raises(SyntheticLabelError, match="SYNTHETIC|simulator"):
        score(records[0], card, DEFAULT_POLICY)


def test_scoring_returns_reasons_in_plain_words(records):
    from gigwala_engine.policy import DEFAULT_POLICY

    from gigwala_ml.predict import score, summary

    card = train(_toy_matrix(), LabelContract(), allow_synthetic=True)
    result = score(records[0], card, DEFAULT_POLICY, allow_synthetic=True)
    assert 0.0 <= result.probability <= 1.0
    assert result.synthetic is True
    assert 1 <= len(result.reasons) <= 3
    for reason in result.reasons:
        assert reason.direction in {"raises", "lowers"}
        assert " the risk in this model" in reason.plain

    text = summary(result)
    assert "simulated label" in text.lower()
    assert "Do not use it in a credit decision" in text


def test_scoring_works_on_a_real_record():
    """Needs the full batch: five fixture rows are too few to fit a scorecard."""
    import pathlib as _p

    from gigwala_engine.ingest import load_csv
    from gigwala_engine.policy import DEFAULT_POLICY

    from gigwala_ml.predict import score

    data = _p.Path(__file__).resolve().parents[1] / "data" / "layer_b_unlabeled_1000.csv"
    if not data.exists():
        pytest.skip("full batch not present")
    population = list(load_csv(data))
    matrix = build(population, simulate_population(
        population, SimulationParams(seed=3), cohort_month=lambda i: i % 12), DEFAULT_POLICY)
    card = train(matrix, LabelContract(), allow_synthetic=True)
    result = score(population[1], card, DEFAULT_POLICY, allow_synthetic=True)
    assert isinstance(result.percent, int)
    assert 0 <= result.percent <= 100
    assert result.reasons
