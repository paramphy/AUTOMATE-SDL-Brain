from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from .maps import add_map_columns, apply_maps_mode, expand_json_columns, maps_enabled

INDEX_FILENAME = "experiment_index.yaml"
DATA_FILENAME = "experimental_data.csv"

CAMPAIGN_COLUMNS = {
    "candidate_index",
    "experiment_id",
    "experiment_name",
    "data_path",
}


def infer_parameter_columns(frame: pd.DataFrame, config: dict[str, Any]) -> list[str]:
    """Use configured inputs, or infer numeric campaign parameters from the data table."""
    configured = [str(column) for column in (config.get("parameter_columns") or [])]
    if configured:
        return configured

    excluded = {
        *CAMPAIGN_COLUMNS,
        str(config.get("candidate_id_column", "candidate_index")),
        str(config.get("experiment_status_column", "experiment_status")),
        *(str(column) for column in (config.get("outcome_columns") or [])),
    }
    inferred: list[str] = []
    for column in frame.columns:
        if column in excluded:
            continue
        numeric = pd.to_numeric(frame[column], errors="coerce")
        if numeric.notna().any():
            inferred.append(str(column))
    return inferred


def read_campaign_index(path: Path) -> dict[str, Any]:
    index_path = path / INDEX_FILENAME
    if not index_path.is_file():
        raise ValueError(f"Campaign index file not found: {index_path}")

    try:
        document = yaml.safe_load(index_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise ValueError(f"Could not read {INDEX_FILENAME}: {error}") from error

    if not isinstance(document, dict) or document.get("schema_version") != 1:
        raise ValueError(f"{INDEX_FILENAME} must be a schema_version 1 YAML mapping.")

    candidates = document.get("candidates")
    selected = document.get("selected_indices")
    total = document.get("total_candidates")
    if not isinstance(candidates, list) or not isinstance(selected, list):
        raise ValueError(f"{INDEX_FILENAME} must contain candidates and selected_indices lists.")
    if isinstance(total, bool) or not isinstance(total, int) or total < 1:
        raise ValueError(f"{INDEX_FILENAME} must contain a positive total_candidates value.")
    if len(candidates) != total:
        raise ValueError(
            f"{INDEX_FILENAME} declares {total} candidates but contains {len(candidates)} mappings."
        )

    expected: dict[int, str] = {}
    for item in candidates:
        if not isinstance(item, dict):
            raise ValueError(f"{INDEX_FILENAME} contains an invalid candidate mapping.")
        value = item.get("index")
        experiment_id = str(item.get("experiment_id") or "").strip()
        if isinstance(value, bool) or not isinstance(value, int) or value < 1 or value > total:
            raise ValueError(f"{INDEX_FILENAME} contains an invalid candidate index: {value!r}.")
        if not experiment_id or value in expected:
            raise ValueError(f"{INDEX_FILENAME} contains a missing or duplicate candidate mapping.")
        expected[value] = experiment_id

    if set(expected) != set(range(1, total + 1)):
        raise ValueError(f"{INDEX_FILENAME} candidate indices must cover 1 through {total}.")

    selected_values: list[int] = []
    for value in selected:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1 or value > total:
            raise ValueError(f"{INDEX_FILENAME} contains an invalid selected index: {value!r}.")
        selected_values.append(value)
    if len(selected_values) != len(set(selected_values)):
        raise ValueError(f"{INDEX_FILENAME} selected_indices contains duplicate values.")

    return document


def load_campaign_data(
    campaign_path: Path,
    config: dict[str, Any],
) -> tuple[pd.DataFrame, dict[str, Any], list[str]]:
    """Read and validate the campaign's read-only index and experimental-data table."""
    campaign = Path(campaign_path).expanduser().resolve()
    if not campaign.exists() or not campaign.is_dir():
        raise ValueError(f"Campaign directory not found or not accessible: {campaign}")

    data_path = campaign / DATA_FILENAME
    if not data_path.is_file():
        raise ValueError(f"Campaign data file not found: {data_path}")

    index = read_campaign_index(campaign)
    try:
        frame = pd.read_csv(data_path)
    except (OSError, UnicodeError, pd.errors.EmptyDataError, pd.errors.ParserError) as error:
        raise ValueError(f"Could not read {DATA_FILENAME}: {error}") from error
    if frame.empty:
        raise ValueError(f"{DATA_FILENAME} contains no candidate rows.")
    # Settings inside lists (processing temperature, time, ramp...) arrive as JSON text.
    frame = expand_json_columns(frame)

    missing_campaign_columns = sorted(CAMPAIGN_COLUMNS - set(frame.columns))
    if missing_campaign_columns:
        raise ValueError(
            f"{DATA_FILENAME} is missing campaign columns: {', '.join(missing_campaign_columns)}"
        )

    total = int(index["total_candidates"])
    numeric_indices = pd.to_numeric(frame["candidate_index"], errors="coerce")
    if numeric_indices.isna().any() or not np.isfinite(numeric_indices.to_numpy(dtype=float)).all():
        raise ValueError("candidate_index in experimental_data.csv must contain finite integers.")
    if (numeric_indices % 1 != 0).any():
        raise ValueError("candidate_index in experimental_data.csv must contain integers.")
    frame["candidate_index"] = numeric_indices.astype(int)
    if frame["candidate_index"].duplicated().any():
        raise ValueError("candidate_index values in experimental_data.csv must be unique.")

    if set(frame["candidate_index"].tolist()) != set(range(1, total + 1)):
        raise ValueError(
            "experimental_data.csv and experiment_index.yaml do not contain the same candidate indices."
        )

    expected_ids = {
        int(item["index"]): str(item["experiment_id"])
        for item in index["candidates"]
    }
    actual_ids = frame.set_index("candidate_index")["experiment_id"].astype(str).to_dict()
    mismatches = [
        candidate_index
        for candidate_index, experiment_id in expected_ids.items()
        if str(actual_ids.get(candidate_index, "")).strip() != experiment_id
    ]
    if mismatches:
        examples = ", ".join(str(value) for value in mismatches[:8])
        raise ValueError(
            "The experiment_id mapping in experimental_data.csv does not match "
            f"experiment_index.yaml (candidate indices: {examples})."
        )

    if maps_enabled(config):
        config = apply_maps_mode(config)
        frame = add_map_columns(frame, campaign, config)

    id_column = str(config.get("candidate_id_column", "candidate_index"))
    if id_column not in frame.columns:
        raise ValueError(f"{DATA_FILENAME} is missing candidate ID column '{id_column}'.")
    ids = frame[id_column]
    if ids.isna().any() or ids.astype(str).str.strip().eq("").any():
        raise ValueError(f"Every campaign row needs a non-empty {id_column}.")
    frame[id_column] = ids.astype(str).str.strip()
    if frame[id_column].duplicated().any():
        raise ValueError(f"Values in candidate ID column '{id_column}' must be unique.")

    parameter_columns = infer_parameter_columns(frame, config)
    if not parameter_columns:
        raise ValueError(
            "No numeric campaign parameters were found. Configure parameter_columns in config.yaml."
        )
    missing_parameters = [column for column in parameter_columns if column not in frame.columns]
    if missing_parameters:
        raise ValueError(
            "experimental_data.csv is missing configured parameter columns: "
            + ", ".join(missing_parameters)
        )

    for column in parameter_columns:
        converted = pd.to_numeric(frame[column], errors="coerce")
        if converted.isna().any() or not np.isfinite(converted.to_numpy(dtype=float)).all():
            raise ValueError(f"Campaign parameter column '{column}' must contain finite numeric values.")
        frame[column] = converted

    outcomes = [str(column) for column in (config.get("outcome_columns") or [])]
    if not outcomes:
        raise ValueError("config.yaml must define at least one outcome_columns entry.")
    for column in outcomes:
        if column not in frame.columns:
            # The orchestrator initially writes inputs and paths. Outcome columns
            # can be added by the experiment-result workflow; missing ones are
            # represented as blank values in memory without editing source files.
            frame[column] = np.nan
        else:
            original_nonempty = frame[column].notna()
            converted = pd.to_numeric(frame[column], errors="coerce")
            if (original_nonempty & converted.isna()).any() or np.isinf(converted.dropna().to_numpy(dtype=float)).any():
                raise ValueError(f"Campaign outcome column '{column}' contains invalid numeric values.")
            frame[column] = converted

    status_column = str(config.get("experiment_status_column", "experiment_status"))
    if status_column in frame.columns:
        states = frame[status_column].fillna("NOT_STARTED").astype(str).str.strip().str.upper()
        states = states.replace({
            "": "NOT_STARTED",
            "NOT STARTED": "NOT_STARTED",
            "PENDING": "NOT_STARTED",
            "QUEUED": "NOT_STARTED",
            "PLANNED": "NOT_STARTED",
            "IN_PROGRESS": "RUNNING",
            "IN PROGRESS": "RUNNING",
            "COMPLETE": "COMPLETED",
            "DONE": "COMPLETED",
            "FINISHED": "COMPLETED",
            "MEASURED": "COMPLETED",
            "ERROR": "FAILED",
            "CANCELLED": "SKIPPED",
            "CANCELED": "SKIPPED",
        })
    else:
        all_outcomes_present = frame[outcomes].notna().all(axis=1)
        states = pd.Series(
            np.where(all_outcomes_present, "COMPLETED", "NOT_STARTED"),
            index=frame.index,
            dtype="string",
        )

    # The campaign index owns the initial/recommended selection list. Keep those
    # candidates out of the Brain's available pool until their results arrive.
    # This is an in-memory hint only; the campaign files are never rewritten.
    selected_indices = {int(value) for value in index["selected_indices"]}
    selected_rows = pd.to_numeric(frame["candidate_index"], errors="coerce").isin(selected_indices)
    all_outcomes_present = frame[outcomes].notna().all(axis=1)
    pending_selected = selected_rows & states.eq("NOT_STARTED")
    states = states.mask(pending_selected & ~all_outcomes_present, "RUNNING")
    states = states.mask(pending_selected & all_outcomes_present, "COMPLETED")

    allowed = {
        "NOT_STARTED", "RUNNING", "COMPLETED", "FAILED", "SKIPPED",
        "PENDING", "QUEUED", "PLANNED",
    }
    invalid_states = sorted(set(states.astype(str)) - allowed)
    if invalid_states:
        raise ValueError(f"Unrecognized {status_column} values: {', '.join(invalid_states)}")
    frame[status_column] = states

    return frame.reset_index(drop=True), index, parameter_columns
