from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .campaign import load_campaign_data
from .maps import apply_maps_mode
from .paths import resolve_workspace_paths

ROOT = Path(__file__).resolve().parents[2]
CONFIG_FILE = ROOT / "config.yaml"
LOCAL_CONFIG_FILE = ROOT / "config.local.yaml"
FRONTEND_DIST = ROOT / "frontend" / "dist"

app = FastAPI(
    title="Standalone Active Learning API",
    version="1.0.0",
    description="Local dashboard API for campaign-directory-driven Ax/BoTorch active learning.",
)


def load_config() -> dict[str, Any]:
    if not CONFIG_FILE.is_file():
        raise HTTPException(status_code=500, detail="config.yaml was not found.")
    try:
        payload = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise HTTPException(status_code=500, detail=f"Could not read config.yaml: {error}") from error
    if not isinstance(payload, dict):
        raise HTTPException(status_code=500, detail="config.yaml must contain a YAML mapping.")
    if LOCAL_CONFIG_FILE.is_file():
        try:
            local = yaml.safe_load(LOCAL_CONFIG_FILE.read_text(encoding="utf-8")) or {}
        except (OSError, UnicodeError, yaml.YAMLError) as error:
            raise HTTPException(status_code=500, detail=f"Could not read config.local.yaml: {error}") from error
        if isinstance(local, dict) and local.get("campaign_path"):
            payload["campaign_path"] = str(local["campaign_path"])
    try:
        return apply_maps_mode(payload)
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=500, detail=f"config.yaml: {error}") from error


def workspace_paths(config: dict[str, Any]) -> dict[str, Path | None]:
    return resolve_workspace_paths(ROOT, config)


def read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeError, yaml.YAMLError):
        return {}
    return value if isinstance(value, dict) else {}


def atomic_write_yaml(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(yaml.safe_dump(payload, sort_keys=False, allow_unicode=True), encoding="utf-8")
    os.replace(temporary, path)


def process_is_alive(path: Path) -> bool:
    try:
        pid = int(path.read_text(encoding="ascii").strip())
        if pid <= 0:
            return False
        os.kill(pid, 0)
        return True
    except (OSError, ValueError, PermissionError):
        return False


def worker_is_alive(paths: dict[str, Path]) -> bool:
    return process_is_alive(paths["worker_pid"]) or process_is_alive(paths["launcher_pid"])


def send_control(paths: dict[str, Path], command: str) -> None:
    atomic_write_yaml(
        paths["control"],
        {
            "command": command,
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source": "react_dashboard",
        },
    )


def csv_frame(path: Path) -> pd.DataFrame:
    if not path.is_file():
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except (OSError, UnicodeError, pd.errors.EmptyDataError, pd.errors.ParserError):
        return pd.DataFrame()


def json_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    if frame.empty:
        return []
    clean = frame.astype(object).where(pd.notna(frame), None)
    return clean.to_dict(orient="records")


def candidate_states(frame: pd.DataFrame, config: dict[str, Any]) -> pd.Series:
    outcomes = list(config.get("outcome_columns") or [])
    status_column = str(config.get("experiment_status_column", "experiment_status"))
    if frame.empty:
        return pd.Series(dtype="string")
    all_outcomes_present = frame.reindex(columns=outcomes).notna().all(axis=1)
    if status_column not in frame.columns:
        return pd.Series(np.where(all_outcomes_present, "COMPLETED", "NOT_STARTED"), index=frame.index, dtype="string")

    states = frame[status_column].fillna("").astype(str).str.strip().str.upper()
    not_started = {"", "NOT_STARTED", "NOT STARTED", "PENDING", "QUEUED", "PLANNED"}
    states = states.mask(states.isin(not_started) & all_outcomes_present, "COMPLETED")
    states = states.mask(states.isin(not_started), "NOT_STARTED")
    aliases = {
        "COMPLETE": "COMPLETED",
        "DONE": "COMPLETED",
        "FINISHED": "COMPLETED",
        "MEASURED": "COMPLETED",
        "IN_PROGRESS": "RUNNING",
        "IN PROGRESS": "RUNNING",
        "ERROR": "FAILED",
        "CANCELLED": "SKIPPED",
        "CANCELED": "SKIPPED",
    }
    return states.replace(aliases)


def candidate_summary(frame: pd.DataFrame, config: dict[str, Any]) -> dict[str, int]:
    if frame.empty:
        return {"total": 0, "completed": 0, "running": 0, "failed": 0, "skipped": 0, "not_started": 0}
    states = candidate_states(frame, config)
    complete = states.isin({"COMPLETED", "COMPLETE", "DONE", "FINISHED", "MEASURED"})
    running = states.isin({"RUNNING", "IN_PROGRESS", "IN PROGRESS"})
    failed = states.isin({"FAILED", "ERROR"})
    skipped = states.isin({"SKIPPED", "CANCELLED", "CANCELED"})
    return {
        "total": int(len(frame)),
        "completed": int(complete.sum()),
        "running": int(running.sum()),
        "failed": int(failed.sum()),
        "skipped": int(skipped.sum()),
        "not_started": int((~(complete | running | failed | skipped)).sum()),
    }


def start_worker(paths: dict[str, Path | None]) -> tuple[str, int | None]:
    if worker_is_alive(paths):
        send_control(paths, "RESUME")
        return "Worker already exists; resume command sent.", None
    if paths.get("campaign") is None or not paths["candidate"].is_file() or not paths["index"].is_file():
        raise HTTPException(
            status_code=400,
            detail="Select a valid campaign directory containing experiment_index.yaml and experimental_data.csv first.",
        )

    paths["workspace"].mkdir(parents=True, exist_ok=True)
    paths["worker_log"].parent.mkdir(parents=True, exist_ok=True)
    send_control(paths, "START")
    command = [sys.executable, str(ROOT / "run.py")]
    creationflags = 0
    popen_options: dict[str, Any] = {}
    if os.name == "nt":
        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_options["start_new_session"] = True

    with paths["worker_log"].open("a", encoding="utf-8") as log_handle:
        process = subprocess.Popen(
            command,
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            close_fds=True,
            creationflags=creationflags,
            **popen_options,
        )
    paths["launcher_pid"].write_text(str(process.pid), encoding="ascii")
    return f"Active-learning worker started (PID {process.pid}).", process.pid


def read_log(path: Path, limit: int = 120) -> list[str]:
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return lines[-limit:]


def selected_campaign_data(
    config: dict[str, Any],
    paths: dict[str, Path | None],
) -> tuple[pd.DataFrame, dict[str, Any], list[str]]:
    campaign_path = paths.get("campaign")
    if not config.get("campaign_path") or campaign_path is None:
        return pd.DataFrame(), {}, []
    return load_campaign_data(campaign_path, config)


def pick_campaign_directory(initial_dir: str = "") -> str:
    """Open the native folder picker on the machine hosting this local API."""
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError as error:
        raise HTTPException(
            status_code=503,
            detail="The native folder picker is unavailable. Enter the campaign directory path manually.",
        ) from error

    root = None
    try:
        root = tk.Tk()
        root.withdraw()
        try:
            root.attributes("-topmost", True)
            root.update_idletasks()
        except tk.TclError:
            pass
        options: dict[str, Any] = {
            "title": "Select campaign data directory",
            "mustexist": True,
        }
        if initial_dir and Path(initial_dir).expanduser().is_dir():
            options["initialdir"] = str(Path(initial_dir).expanduser())
        selected = filedialog.askdirectory(parent=root, **options)
        return str(selected or "")
    except Exception as error:
        raise HTTPException(
            status_code=503,
            detail=f"Could not open the native folder picker: {error}. Enter the campaign directory path manually.",
        ) from error
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass


def make_dashboard_payload(config: dict[str, Any], paths: dict[str, Path | None]) -> dict[str, Any]:
    campaign_error = ""
    campaign_index: dict[str, Any] = {}
    parameter_columns: list[str] = []
    try:
        candidates, campaign_index, parameter_columns = selected_campaign_data(config, paths)
    except (OSError, ValueError) as error:
        candidates = pd.DataFrame()
        campaign_error = str(error)

    dashboard_config = dict(config)
    if parameter_columns:
        dashboard_config["parameter_columns"] = parameter_columns
    recommendations = csv_frame(paths["recommendations"])
    status = read_yaml(paths["status"])
    counts = candidate_summary(candidates, dashboard_config)
    config_view = {
        "candidate_id_column": str(config.get("candidate_id_column", "candidate_index")),
        "experiment_status_column": str(config.get("experiment_status_column", "experiment_status")),
        "parameter_columns": list(dashboard_config.get("parameter_columns") or []),
        "outcome_columns": list(config.get("outcome_columns") or []),
        "batch_size": int(config.get("batch_size", 5)),
        "minimum_observations_per_metric": int(config.get("minimum_observations_per_metric", 8)),
        "poll_interval_seconds": float(config.get("poll_interval_seconds", 10)),
    }
    history = status.get("history") if isinstance(status.get("history"), list) else []
    recommendation_records = json_records(recommendations.tail(50))
    candidate_records = json_records(candidates.head(1000))
    return {
        "config": config_view,
        "workspace": str(paths["workspace"]),
        "campaign_path": str(config.get("campaign_path") or ""),
        "campaign_valid": bool(
            config.get("campaign_path")
            and not campaign_error
            and paths["candidate"].is_file()
            and paths["index"].is_file()
        ),
        "campaign_error": campaign_error,
        "experimental_data_path": str(paths["candidate"]),
        "experiment_index_path": str(paths["index"]),
        "campaign": {
            "campaign_id": campaign_index.get("campaign_id"),
            "source_campaign_id": campaign_index.get("source_campaign_id"),
            "total_candidates": campaign_index.get("total_candidates", 0),
            "selected_indices": campaign_index.get("selected_indices", []),
            "converged": bool(campaign_index.get("converged", False)),
        },
        "recommendations_exists": paths["recommendations"].is_file(),
        "counts": counts,
        "status": status,
        "history": history,
        "worker_alive": worker_is_alive(paths),
        "candidate_rows": candidate_records,
        "candidate_rows_truncated": len(candidates) > len(candidate_records),
        "recommendations": recommendation_records,
        "recommendation_total": int(len(recommendations)),
        "worker_logs": read_log(paths["worker_log"], 80),
        "last_updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "application": "standalone-active-learning"}


@app.get("/api/dashboard")
def dashboard() -> dict[str, Any]:
    config = load_config()
    paths = workspace_paths(config)
    return make_dashboard_payload(config, paths)


@app.get("/api/campaign/browse")
async def browse_campaign_directory(initial_dir: str = Query("")) -> dict[str, Any]:
    config = load_config()
    if worker_is_alive(workspace_paths(config)):
        raise HTTPException(status_code=409, detail="Stop the worker before changing the campaign directory.")
    selected = pick_campaign_directory(initial_dir)
    return {"path": selected, "cancelled": not bool(selected)}


@app.post("/api/campaign")
async def set_campaign_source(request: Request) -> dict[str, Any]:
    """Select a campaign data directory without copying or modifying its files."""
    config = load_config()
    if worker_is_alive(workspace_paths(config)):
        raise HTTPException(status_code=409, detail="Stop the worker before changing the campaign directory.")
    try:
        payload = await request.json()
    except Exception as error:
        raise HTTPException(status_code=400, detail="Expected a JSON object containing the campaign directory path.") from error
    raw_path = str((payload or {}).get("path", "")).strip()
    if not raw_path:
        raise HTTPException(status_code=400, detail="Select or enter the full path to a campaign directory.")

    campaign = Path(raw_path).expanduser()
    if not campaign.is_absolute():
        campaign = ROOT / campaign
    campaign = campaign.resolve()
    try:
        frame, index, parameter_columns = load_campaign_data(campaign, config)
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    atomic_write_yaml(LOCAL_CONFIG_FILE, {"campaign_path": str(campaign)})
    updated_config = load_config()
    updated_paths = workspace_paths(updated_config)
    return {
        "message": (
            f"Using campaign {index.get('campaign_id') or campaign.name} "
            f"({len(frame)} candidate experiments)."
        ),
        "campaign_path": str(campaign),
        "workspace": str(updated_paths["workspace"]),
        "campaign_id": index.get("campaign_id"),
        "total_candidates": int(index["total_candidates"]),
        "parameter_columns": parameter_columns,
    }


@app.get("/api/candidates")
def get_candidates(
    offset: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=250),
    state: str = Query("ALL"),
) -> dict[str, Any]:
    config = load_config()
    paths = workspace_paths(config)
    if not config.get("campaign_path"):
        frame = pd.DataFrame()
    else:
        try:
            frame, _index, parameter_columns = selected_campaign_data(config, paths)
        except (OSError, ValueError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        config = dict(config)
        if parameter_columns:
            config["parameter_columns"] = parameter_columns
    if frame.empty:
        return {"rows": [], "offset": offset, "limit": limit, "total": 0}
    frame = frame.copy()
    state_column = "_ui_state"
    frame[state_column] = candidate_states(frame, config)
    if state.upper() != "ALL":
        frame = frame[frame[state_column].str.upper() == state.upper()]
    rows = json_records(frame.iloc[offset : offset + limit].drop(columns=[state_column]))
    return {"rows": rows, "offset": offset, "limit": limit, "total": int(len(frame))}


@app.get("/api/recommendations")
def get_recommendations(offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=250)) -> dict[str, Any]:
    config = load_config()
    paths = workspace_paths(config)
    frame = csv_frame(paths["recommendations"])
    ordered = frame.iloc[::-1].reset_index(drop=True)
    return {"rows": json_records(ordered.iloc[offset : offset + limit]), "offset": offset, "limit": limit, "total": int(len(ordered))}


@app.post("/api/worker/{command}")
def control_worker(command: str) -> dict[str, Any]:
    normalized = command.strip().upper()
    if normalized not in {"START", "PAUSE", "RESUME", "STOP"}:
        raise HTTPException(status_code=404, detail="Unknown worker command.")
    config = load_config()
    paths = workspace_paths(config)
    if normalized == "START":
        message, pid = start_worker(paths)
        return {"message": message, "pid": pid, "worker_alive": worker_is_alive(paths)}
    if normalized == "RESUME" and not worker_is_alive(paths):
        message, pid = start_worker(paths)
        return {"message": message, "pid": pid, "worker_alive": worker_is_alive(paths)}
    send_control(paths, normalized)
    return {"message": f"{normalized.title()} command sent to the worker.", "pid": None, "worker_alive": worker_is_alive(paths)}


@app.get("/api/logs")
def get_logs(kind: str = Query("worker", pattern="^(worker|api)$"), limit: int = Query(160, ge=1, le=500)) -> dict[str, Any]:
    config = load_config()
    paths = workspace_paths(config)
    path = paths["worker_log"] if kind == "worker" else paths["api_log"]
    return {"kind": kind, "lines": read_log(path, limit)}


@app.get("/api/download/{kind}")
def download_csv(kind: str):
    config = load_config()
    paths = workspace_paths(config)
    path = paths["candidate"] if kind == "candidates" else paths["recommendations"] if kind == "recommendations" else None
    if path is None:
        raise HTTPException(status_code=404, detail="Unknown download type.")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="The requested CSV does not exist yet.")
    return FileResponse(path, filename=path.name, media_type="text/csv")


if FRONTEND_DIST.is_dir():
    assets = FRONTEND_DIST / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")


@app.get("/{requested_path:path}")
def frontend(requested_path: str):
    if requested_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="API endpoint not found.")
    index_file = FRONTEND_DIST / "index.html"
    if not index_file.is_file():
        return JSONResponse(
            status_code=503,
            content={
                "detail": "The React dashboard has not been built. Run npm install and npm run build inside frontend/.",
            },
        )
    requested_file = (FRONTEND_DIST / requested_path).resolve()
    try:
        requested_file.relative_to(FRONTEND_DIST.resolve())
    except ValueError:
        raise HTTPException(status_code=404, detail="Not found.")
    if requested_path and requested_file.is_file():
        return FileResponse(requested_file)
    return FileResponse(index_file)
