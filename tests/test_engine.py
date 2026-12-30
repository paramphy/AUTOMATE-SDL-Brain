from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from active_learning.engine import ActiveLearningEngine, InsufficientObservationsError


@pytest.fixture
def engine(tmp_path):
    config = {
        "workspace": "data",
        "candidate_id_column": "candidate_id",
        "experiment_status_column": "experiment_status",
        "parameter_columns": ["x", "y", "fixed_parameter"],
        "outcome_columns": ["outcome_a", "outcome_b"],
        "minimum_observations_per_metric": 5,
        "batch_size": 2,
        "poll_interval_seconds": 2,
        "random_seed": 17,
    }
    return ActiveLearningEngine(config, tmp_path)


def make_frame(count: int = 12) -> pd.DataFrame:
    x = np.linspace(0.0, 1.0, count)
    y = np.linspace(1.0, 0.0, count)
    frame = pd.DataFrame({
        "candidate_id": [f"C-{index:03d}" for index in range(count)],
        "x": x,
        "y": y,
        "fixed_parameter": 3.0,
        "outcome_a": 0.5 + x * 0.8 + 0.02 * np.sin(7 * x),
        "outcome_b": 2.0 - y * 0.6 + 0.03 * np.cos(5 * y),
        "experiment_status": ["COMPLETED"] * count,
    })
    return frame


def test_candidate_state_supports_partial_outcomes(engine):
    frame = make_frame(6)
    frame.loc[0, "outcome_b"] = np.nan
    frame.loc[0, "experiment_status"] = "COMPLETED"
    frame.loc[1, "experiment_status"] = "RUNNING"
    frame.loc[2, "experiment_status"] = "FAILED"

    states = engine.candidate_states(frame)

    assert states.iloc[0] == "COMPLETED"
    assert states.iloc[1] == "RUNNING"
    assert states.iloc[2] == "FAILED"

    assert len(engine.metric_training_frame(frame, "outcome_a")) == 6
    assert len(engine.metric_training_frame(frame, "outcome_b")) == 5


def test_fixed_parameters_are_not_active_gp_dimensions(engine):
    frame = make_frame(12)
    active = [
        name for name in engine.parameter_columns
        if frame[name].nunique(dropna=True) > 1
    ]
    assert active == ["x", "y"]


def test_candidate_pool_rejects_duplicate_candidate_ids(engine):
    frame = make_frame(5)
    frame.loc[1, "candidate_id"] = frame.loc[0, "candidate_id"]
    engine.workspace.mkdir(parents=True, exist_ok=True)
    frame.to_csv(engine.candidate_file, index=False)

    with pytest.raises(ValueError, match="must be unique"):
        engine.load_candidate_pool()


def test_model_fit_and_greedy_qnipv_batch(engine):
    frame = make_frame(14)
    frame.loc[10:, engine.outcome_columns] = np.nan
    frame.loc[10:, "experiment_status"] = "NOT_STARTED"

    models, normalized_pool, active_parameters = engine.fit_outcome_models(frame)
    recommendations = engine.score_candidates(
        models,
        normalized_pool,
        candidate_positions=[10, 11, 12, 13],
    )

    assert set(models) == {"outcome_a", "outcome_b"}
    assert active_parameters == ["x", "y"]
    assert len(recommendations) == 2
    assert recommendations["candidate_position"].nunique() == 2
    assert recommendations["batch_order"].tolist() == [1, 2]
    assert np.isfinite(recommendations["combined_acquisition_score"]).all()


def test_ax_trial_ledger_rebuilds_from_csv(engine):
    frame = make_frame(8)
    client = engine.create_ax_ledger(frame)
    assert client is not None
    assert engine.ax_completed_trial_count(client) == 8
