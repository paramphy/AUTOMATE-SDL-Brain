from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import yaml

from active_learning.campaign import load_campaign_data


def make_campaign(folder: Path, *, mismatched_id: bool = False, include_outcomes: bool = False) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    index = {
        "schema_version": 1,
        "campaign_id": "RUN-001",
        "source_campaign_id": "SOURCE-001",
        "batch_size": 10,
        "total_candidates": 2,
        "selected_indices": [1],
        "converged": False,
        "candidates": [
            {"index": 1, "experiment_id": "EXP-001", "experiment_name": "Experiment 001", "setup_path": "experiments/EXP-001/experiment_setup.yaml"},
            {"index": 2, "experiment_id": "EXP-002", "experiment_name": "Experiment 002", "setup_path": "experiments/EXP-002/experiment_setup.yaml"},
        ],
    }
    (folder / "experiment_index.yaml").write_text(yaml.safe_dump(index), encoding="utf-8")
    rows = [
        {
            "candidate_index": 1,
            "experiment_id": "WRONG" if mismatched_id else "EXP-001",
            "experiment_name": "Experiment 001",
            "data_path": "data/EXP-001",
            "temperature_C": 390,
            "composition_fraction": 0.2,
        },
        {
            "candidate_index": 2,
            "experiment_id": "EXP-002",
            "experiment_name": "Experiment 002",
            "data_path": "data/EXP-002",
            "temperature_C": 420,
            "composition_fraction": 0.4,
        },
    ]
    if include_outcomes:
        rows[0].update({"bandgap_eV": 1.5, "resistance_ohm": 190.0})
        rows[1].update({"bandgap_eV": None, "resistance_ohm": None})
    pd.DataFrame(rows).to_csv(folder / "experimental_data.csv", index=False)
    return folder


def test_load_campaign_infers_numeric_parameters_and_adds_blank_outcomes(tmp_path: Path):
    campaign = make_campaign(tmp_path / "campaign")

    frame, index, parameters = load_campaign_data(
        campaign,
        {
            "candidate_id_column": "candidate_index",
            "parameter_columns": [],
            "outcome_columns": ["bandgap_eV", "resistance_ohm"],
        },
    )

    assert parameters == ["temperature_C", "composition_fraction"]
    assert frame["candidate_index"].tolist() == ["1", "2"]
    assert frame["bandgap_eV"].isna().all()
    assert frame["resistance_ohm"].isna().all()
    assert frame["experiment_status"].tolist() == ["RUNNING", "NOT_STARTED"]
    assert index["campaign_id"] == "RUN-001"


def test_load_campaign_uses_explicit_parameter_columns(tmp_path: Path):
    campaign = make_campaign(tmp_path / "campaign")

    frame, _index, parameters = load_campaign_data(
        campaign,
        {
            "candidate_id_column": "candidate_index",
            "parameter_columns": ["temperature_C"],
            "outcome_columns": ["bandgap_eV"],
        },
    )

    assert parameters == ["temperature_C"]
    assert frame["temperature_C"].tolist() == [390, 420]


def test_load_campaign_rejects_index_data_mapping_mismatch(tmp_path: Path):
    campaign = make_campaign(tmp_path / "campaign", mismatched_id=True)

    with pytest.raises(ValueError, match="does not match"):
        load_campaign_data(
            campaign,
            {
                "candidate_id_column": "candidate_index",
                "parameter_columns": [],
                "outcome_columns": ["bandgap_eV"],
            },
        )


def test_load_campaign_does_not_modify_source_files(tmp_path: Path):
    campaign = make_campaign(tmp_path / "campaign", include_outcomes=True)
    data_before = (campaign / "experimental_data.csv").read_bytes()
    index_before = (campaign / "experiment_index.yaml").read_bytes()

    load_campaign_data(
        campaign,
        {
            "candidate_id_column": "candidate_index",
            "parameter_columns": [],
            "outcome_columns": ["bandgap_eV", "resistance_ohm"],
        },
    )

    assert (campaign / "experimental_data.csv").read_bytes() == data_before
    assert (campaign / "experiment_index.yaml").read_bytes() == index_before
