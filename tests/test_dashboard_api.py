from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from active_learning import dashboard_api  # noqa: E402


@pytest.fixture
def dashboard_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    config = {
        "workspace": "data",
        "candidate_id_column": "candidate_id",
        "experiment_status_column": "experiment_status",
        "parameter_columns": ["temperature", "composition"],
        "outcome_columns": ["bandgap", "resistance"],
        "batch_size": 3,
        "minimum_observations_per_metric": 5,
        "poll_interval_seconds": 10,
    }
    workspace = tmp_path / "data"
    paths = {
        "workspace": workspace,
        "candidate": workspace / "candidate_pool.csv",
        "recommendations": workspace / "recommendations.csv",
        "status": workspace / "status.yaml",
        "control": workspace / "control.yaml",
        "worker_pid": workspace / ".active_learning.pid",
        "launcher_pid": workspace / ".dashboard_worker_launcher.pid",
        "worker_log": workspace / "logs" / "active_learning.log",
        "api_log": workspace / "logs" / "dashboard_api.log",
    }
    workspace.mkdir(parents=True)
    initial = pd.DataFrame(
        [
            {"candidate_id": "C-001", "temperature": 380, "composition": 0.2, "bandgap": 1.4, "resistance": 200, "experiment_status": "COMPLETED"},
            {"candidate_id": "C-002", "temperature": 410, "composition": 0.3, "bandgap": None, "resistance": None, "experiment_status": "NOT_STARTED"},
        ]
    )
    initial.to_csv(paths["candidate"], index=False)

    monkeypatch.setattr(dashboard_api, "load_config", lambda: config)
    monkeypatch.setattr(dashboard_api, "workspace_paths", lambda _config: paths)
    monkeypatch.setattr(dashboard_api, "LOCAL_CONFIG_FILE", tmp_path / "config.local.yaml")
    return TestClient(dashboard_api.app), paths


def test_dashboard_reports_candidate_counts(dashboard_client):
    client, _paths = dashboard_client
    response = client.get("/api/dashboard")

    assert response.status_code == 200
    payload = response.json()
    assert payload["counts"] == {
        "total": 2,
        "completed": 1,
        "running": 0,
        "failed": 0,
        "skipped": 0,
        "not_started": 1,
    }
    assert payload["config"]["batch_size"] == 3
    assert payload["candidate_csv_path"] == ""


def test_candidate_filter_returns_only_requested_state(dashboard_client):
    client, _paths = dashboard_client
    response = client.get("/api/candidates?offset=0&limit=25&state=COMPLETED")

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["rows"][0]["candidate_id"] == "C-001"


def test_import_backups_old_candidate_pool(dashboard_client):
    client, paths = dashboard_client
    csv_text = (
        "candidate_id,temperature,composition,bandgap,resistance,experiment_status\n"
        "C-003,420,0.35,,,NOT_STARTED\n"
        "C-004,430,0.40,1.5,180,COMPLETED\n"
    )
    response = client.post("/api/candidates/import", content=csv_text.encode("utf-8"))

    assert response.status_code == 200
    assert response.json()["rows"] == 2
    assert response.json()["backup"]
    assert len(list(paths["workspace"].glob("candidate_pool_backup_*.csv"))) == 1
    imported = pd.read_csv(paths["candidate"])
    assert imported["candidate_id"].tolist() == ["C-003", "C-004"]


def test_import_rejects_duplicate_ids_without_replacing_pool(dashboard_client):
    client, paths = dashboard_client
    previous = paths["candidate"].read_bytes()
    csv_text = (
        "candidate_id,temperature,composition,bandgap,resistance,experiment_status\n"
        "C-001,420,0.35,,,NOT_STARTED\n"
        "C-001,430,0.40,1.5,180,COMPLETED\n"
    )
    response = client.post("/api/candidates/import", content=csv_text.encode("utf-8"))

    assert response.status_code == 400
    assert "unique" in response.json()["detail"]
    assert paths["candidate"].read_bytes() == previous


def test_blank_status_is_inferred_and_filtered_consistently(dashboard_client):
    client, paths = dashboard_client
    frame = pd.read_csv(paths["candidate"])
    frame.loc[1, ["bandgap", "resistance", "experiment_status"]] = [1.55, 175.0, ""]
    frame.to_csv(paths["candidate"], index=False)

    completed = client.get("/api/candidates?state=COMPLETED")
    not_started = client.get("/api/candidates?state=NOT_STARTED")

    assert completed.status_code == 200
    assert completed.json()["total"] == 2
    assert not_started.status_code == 200
    assert not_started.json()["total"] == 0



def test_set_candidate_source_saves_local_path_without_copying_csv(dashboard_client, tmp_path: Path):
    client, paths = dashboard_client
    source = tmp_path / "another_experiment.csv"
    source.write_text(
        "candidate_id,temperature,composition,bandgap,resistance,experiment_status\n"
        "X-001,390,0.22,1.45,190,COMPLETED\n"
        "X-002,420,0.31,,,NOT_STARTED\n",
        encoding="utf-8",
    )
    original = source.read_bytes()

    response = client.post("/api/source", json={"path": str(source)})

    assert response.status_code == 200
    assert response.json()["candidate_csv_path"] == str(source.resolve())
    assert "candidate_csv_path" in (tmp_path / "config.local.yaml").read_text(encoding="utf-8")
    assert source.read_bytes() == original
    assert paths["candidate"].exists()


def test_set_candidate_source_rejects_missing_file(dashboard_client, tmp_path: Path):
    client, _paths = dashboard_client
    response = client.post("/api/source", json={"path": str(tmp_path / "missing.csv")})
    assert response.status_code == 400
    assert "not found" in response.json()["detail"].lower()


def test_set_candidate_source_rejects_bad_schema(dashboard_client, tmp_path: Path):
    client, _paths = dashboard_client
    source = tmp_path / "bad.csv"
    source.write_text("id,x,y\n1,2,3\n", encoding="utf-8")
    response = client.post("/api/source", json={"path": str(source)})
    assert response.status_code == 400
    assert "missing required columns" in response.json()["detail"].lower()


def test_set_candidate_source_is_blocked_while_worker_runs(dashboard_client, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    client, _paths = dashboard_client
    source = tmp_path / "valid.csv"
    source.write_text(
        "candidate_id,temperature,composition,bandgap,resistance,experiment_status\n"
        "X-001,390,0.22,1.45,190,COMPLETED\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(dashboard_api, "worker_is_alive", lambda _paths: True)
    response = client.post("/api/source", json={"path": str(source)})
    assert response.status_code == 409
