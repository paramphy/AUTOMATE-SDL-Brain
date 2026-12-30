from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from active_learning import dashboard_api  # noqa: E402


def create_campaign(folder: Path, *, mismatched_id: bool = False) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    candidates = [
        {"index": 1, "experiment_id": "EXP-001", "experiment_name": "Experiment 001", "setup_path": "experiments/EXP-001/experiment_setup.yaml"},
        {"index": 2, "experiment_id": "EXP-002", "experiment_name": "Experiment 002", "setup_path": "experiments/EXP-002/experiment_setup.yaml"},
    ]
    index = {
        "schema_version": 1,
        "campaign_id": "CAMPAIGN-RUN-001",
        "source_campaign_id": "CAMPAIGN-001",
        "batch_size": 10,
        "total_candidates": 2,
        "selected_indices": [1],
        "converged": False,
        "candidates": candidates,
    }
    (folder / "experiment_index.yaml").write_text(
        yaml.safe_dump(index, sort_keys=False),
        encoding="utf-8",
    )
    csv = pd.DataFrame(
        [
            {
                "candidate_index": 1,
                "experiment_id": "WRONG-ID" if mismatched_id else "EXP-001",
                "experiment_name": "Experiment 001",
                "data_path": "data/EXP-001",
                "temperature": 390,
                "composition": 0.22,
                "bandgap": 1.45,
                "resistance": 190,
                "experiment_status": "COMPLETED",
            },
            {
                "candidate_index": 2,
                "experiment_id": "EXP-002",
                "experiment_name": "Experiment 002",
                "data_path": "data/EXP-002",
                "temperature": 420,
                "composition": 0.31,
                "bandgap": None,
                "resistance": None,
                "experiment_status": "NOT_STARTED",
            },
        ]
    )
    csv.to_csv(folder / "experimental_data.csv", index=False)
    return folder


@pytest.fixture
def dashboard_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    config = {
        "workspace": "data",
        "candidate_id_column": "candidate_index",
        "experiment_status_column": "experiment_status",
        # The Brain auto-detects the campaign's numeric scientific inputs.
        "parameter_columns": [],
        "outcome_columns": ["bandgap", "resistance"],
        "batch_size": 3,
        "minimum_observations_per_metric": 5,
        "poll_interval_seconds": 10,
    }
    campaign = create_campaign(tmp_path / "campaign-run")
    config["campaign_path"] = str(campaign)
    local_config = tmp_path / "config.local.yaml"

    monkeypatch.setattr(dashboard_api, "ROOT", tmp_path)
    monkeypatch.setattr(dashboard_api, "LOCAL_CONFIG_FILE", local_config)

    def load_test_config():
        result = dict(config)
        if local_config.is_file():
            local = yaml.safe_load(local_config.read_text(encoding="utf-8")) or {}
            if isinstance(local, dict) and local.get("campaign_path"):
                result["campaign_path"] = str(local["campaign_path"])
        return result

    monkeypatch.setattr(dashboard_api, "load_config", load_test_config)
    return TestClient(dashboard_api.app), campaign, local_config, config


def test_dashboard_reports_campaign_counts_and_metadata(dashboard_client):
    client, campaign, _local_config, _config = dashboard_client
    response = client.get("/api/dashboard")

    assert response.status_code == 200
    payload = response.json()
    assert payload["campaign_valid"] is True
    assert payload["campaign_path"] == str(campaign.resolve())
    assert payload["campaign"]["campaign_id"] == "CAMPAIGN-RUN-001"
    assert payload["campaign"]["source_campaign_id"] == "CAMPAIGN-001"
    assert payload["campaign"]["total_candidates"] == 2
    assert payload["campaign"]["selected_indices"] == [1]
    assert payload["counts"] == {
        "total": 2,
        "completed": 1,
        "running": 0,
        "failed": 0,
        "skipped": 0,
        "not_started": 1,
    }
    assert payload["config"]["batch_size"] == 3
    assert payload["config"]["parameter_columns"] == ["temperature", "composition"]
    assert payload["experimental_data_path"] == str(campaign / "experimental_data.csv")
    assert payload["experiment_index_path"] == str(campaign / "experiment_index.yaml")


def test_candidate_filter_returns_only_requested_state(dashboard_client):
    client, _campaign, _local_config, _config = dashboard_client
    response = client.get("/api/candidates?offset=0&limit=25&state=COMPLETED")

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["rows"][0]["candidate_index"] == "1"


def test_select_campaign_saves_path_without_copying_or_modifying_source(dashboard_client, tmp_path: Path):
    client, _campaign, local_config, _config = dashboard_client
    selected = create_campaign(tmp_path / "another-campaign")
    data_file = selected / "experimental_data.csv"
    index_file = selected / "experiment_index.yaml"
    original_data = data_file.read_bytes()
    original_index = index_file.read_bytes()

    response = client.post("/api/campaign", json={"path": str(selected)})

    assert response.status_code == 200
    assert response.json()["campaign_path"] == str(selected.resolve())
    assert response.json()["campaign_id"] == "CAMPAIGN-RUN-001"
    assert response.json()["total_candidates"] == 2
    saved = yaml.safe_load(local_config.read_text(encoding="utf-8"))
    assert saved["campaign_path"] == str(selected.resolve())
    assert data_file.read_bytes() == original_data
    assert index_file.read_bytes() == original_index
    assert Path(response.json()["workspace"]).is_relative_to((tmp_path / "data" / "runs").resolve())
    assert selected not in Path(response.json()["workspace"]).parents


def test_select_campaign_rejects_missing_directory(dashboard_client, tmp_path: Path):
    client, _campaign, _local_config, _config = dashboard_client
    response = client.post("/api/campaign", json={"path": str(tmp_path / "missing-campaign")})

    assert response.status_code == 400
    assert "not found" in response.json()["detail"].lower()


def test_select_campaign_rejects_mismatched_index_mapping(dashboard_client, tmp_path: Path):
    client, _campaign, _local_config, _config = dashboard_client
    invalid = create_campaign(tmp_path / "mismatched-campaign", mismatched_id=True)

    response = client.post("/api/campaign", json={"path": str(invalid)})

    assert response.status_code == 400
    assert "does not match" in response.json()["detail"].lower()


def test_select_campaign_is_blocked_while_worker_runs(dashboard_client, monkeypatch: pytest.MonkeyPatch):
    client, campaign, _local_config, _config = dashboard_client
    monkeypatch.setattr(dashboard_api, "worker_is_alive", lambda _paths: True)

    response = client.post("/api/campaign", json={"path": str(campaign)})

    assert response.status_code == 409


def test_browse_campaign_calls_native_directory_picker(dashboard_client, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    client, campaign, _local_config, _config = dashboard_client
    selected = tmp_path / "picked-campaign"
    selected.mkdir()
    monkeypatch.setattr(dashboard_api, "pick_campaign_directory", lambda _initial: str(selected))

    response = client.get("/api/campaign/browse", params={"initial_dir": str(campaign)})

    assert response.status_code == 200
    assert response.json() == {"path": str(selected), "cancelled": False}


def test_browse_campaign_returns_cancelled_when_picker_is_closed(dashboard_client, monkeypatch: pytest.MonkeyPatch):
    client, _campaign, _local_config, _config = dashboard_client
    monkeypatch.setattr(dashboard_api, "pick_campaign_directory", lambda _initial: "")

    response = client.get("/api/campaign/browse")

    assert response.status_code == 200
    assert response.json() == {"path": "", "cancelled": True}
