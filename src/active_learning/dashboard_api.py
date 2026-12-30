from __future__ import annotations

import io
import os
import shutil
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

from .paths import resolve_workspace_paths

ROOT = Path(__file__).resolve().parents[2]
CONFIG_FILE = ROOT / "config.yaml"
LOCAL_CONFIG_FILE = ROOT / "config.local.yaml"
FRONTEND_DIST = ROOT / "frontend" / "dist"

app = FastAPI(
    title="Standalone Active Learning API",
    version="1.0.0",
    description="Local dashboard API for the CSV-driven Ax/BoTorch active-learning worker.",
)


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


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
        if isinstance(local, dict) and local.get("candidate_csv_path"):
            payload["candidate_csv_path"] = str(local["candidate_csv_path"])
    return payload


def workspace_paths(config: dict[str, Any]) -> dict[str, Path]:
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
    all_outcomes_present = frame[outcomes].notna().all(axis=1)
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


def validate_candidate_csv(data: bytes, config: dict[str, Any]) -> pd.DataFrame:
    id_column = str(config.get("candidate_id_column", "candidate_id"))
    status_column = str(config.get("experiment_status_column", "experiment_status"))
    parameters = list(config.get("parameter_columns") or [])
    outcomes = list(config.get("outcome_columns") or [])
    if not parameters or not outcomes:
        raise ValueError("config.yaml must define at least one parameter and one outcome column.")
    try:
        frame = pd.read_csv(io.BytesIO(data), dtype={id_column: "string"})
    except Exception as error:
        raise ValueError(f"Could not read the CSV: {error}") from error

    required = [id_column, *parameters, *outcomes]
    missing = [column for column in required if column not in frame.columns]
    if missing:
        raise ValueError("Missing required columns: " + ", ".join(missing))
    if frame.empty:
        raise ValueError("The CSV contains no candidate rows.")

    ids = frame[id_column]
    if ids.isna().any() or ids.astype(str).str.strip().eq("").any():
        raise ValueError(f"Every row needs a non-empty {id_column}.")
    frame[id_column] = ids.astype(str).str.strip()
    duplicated = frame[id_column].duplicated(keep=False)
    if duplicated.any():
        examples = frame.loc[duplicated, id_column].head(6).tolist()
        raise ValueError(f"Candidate IDs must be unique. Duplicates include: {examples}")

    for column in parameters:
        converted = pd.to_numeric(frame[column], errors="coerce")
        if converted.isna().any() or not np.isfinite(converted.to_numpy(dtype=float)).all():
            raise ValueError(f"Parameter column '{column}' must contain only finite numeric values.")
        frame[column] = converted

    for column in outcomes:
        original_nonempty = frame[column].notna()
        converted = pd.to_numeric(frame[column], errors="coerce")
        invalid = original_nonempty & converted.isna()
        if invalid.any() or np.isinf(converted.dropna().to_numpy(dtype=float)).any():
            raise ValueError(f"Outcome column '{column}' contains a non-numeric or infinite value.")
        frame[column] = converted

    if status_column in frame.columns:
        allowed = {"NOT_STARTED", "RUNNING", "COMPLETED", "FAILED", "SKIPPED", "PENDING", "QUEUED", "PLANNED"}
        frame[status_column] = frame[status_column].fillna("NOT_STARTED").astype(str).str.strip().str.upper()
        invalid_states = sorted(set(frame[status_column]) - allowed)
        if invalid_states:
            raise ValueError(f"Unrecognized experiment_status values: {', '.join(invalid_states)}")
    return frame


def start_worker(paths: dict[str, Path]) -> tuple[str, int | None]:
    if worker_is_alive(paths):
        send_control(paths, "RESUME")
        return "Worker already exists; resume command sent.", None
    if not paths["candidate"].is_file():
        raise HTTPException(status_code=400, detail="No candidate CSV is configured or the selected file is unavailable. Set its path in the Candidate Pool page first.")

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


def make_dashboard_payload(config: dict[str, Any], paths: dict[str, Path]) -> dict[str, Any]:
    candidates = csv_frame(paths["candidate"])
    recommendations = csv_frame(paths["recommendations"])
    status = read_yaml(paths["status"])
    counts = candidate_summary(candidates, config)
    config_view = {
        "candidate_id_column": str(config.get("candidate_id_column", "candidate_id")),
        "experiment_status_column": str(config.get("experiment_status_column", "experiment_status")),
        "parameter_columns": list(config.get("parameter_columns") or []),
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
        "candidate_csv_path": str(config.get("candidate_csv_path") or ""),
        "candidate_exists": paths["candidate"].is_file(),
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


@app.post("/api/source")
async def set_candidate_source(request: Request) -> dict[str, Any]:
    """Select a CSV by local path; the source file is not copied or modified."""
    config = load_config()
    if worker_is_alive(workspace_paths(config)):
        raise HTTPException(status_code=409, detail="Stop the worker before changing the candidate CSV.")
    try:
        payload = await request.json()
    except Exception as error:
        raise HTTPException(status_code=400, detail="Expected a JSON object containing the CSV path.") from error
    raw_path = str((payload or {}).get("path", "")).strip()
    if not raw_path:
        raise HTTPException(status_code=400, detail="Enter the full path to a candidate CSV file.")

    candidate = Path(raw_path).expanduser()
    if not candidate.is_absolute():
        candidate = ROOT / candidate
    candidate = candidate.resolve()
    if candidate.suffix.lower() != ".csv":
        raise HTTPException(status_code=400, detail="The selected file must have a .csv extension.")
    if not candidate.is_file():
        raise HTTPException(status_code=400, detail=f"CSV file not found: {candidate}")
    try:
        frame = validate_candidate_csv(candidate.read_bytes(), config)
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    atomic_write_yaml(LOCAL_CONFIG_FILE, {"candidate_csv_path": str(candidate)})
    updated_config = load_config()
    updated_paths = workspace_paths(updated_config)
    return {
        "message": f"Using {candidate.name} ({len(frame)} candidate rows).",
        "candidate_csv_path": str(candidate),
        "workspace": str(updated_paths["workspace"]),
        "counts": candidate_summary(frame, updated_config),
    }


@app.get("/api/candidates")
def get_candidates(
    offset: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=250),
    state: str = Query("ALL"),
) -> dict[str, Any]:
    config = load_config()
    paths = workspace_paths(config)
    frame = csv_frame(paths["candidate"])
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


@app.post("/api/candidates/import")
async def import_candidates(request: Request) -> dict[str, Any]:
    config = load_config()
    paths = workspace_paths(config)
    raw = await request.body()
    if not raw:
        raise HTTPException(status_code=400, detail="The uploaded CSV is empty.")
    try:
        frame = validate_candidate_csv(raw, config)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    paths["workspace"].mkdir(parents=True, exist_ok=True)
    backup: Path | None = None
    if paths["candidate"].exists():
        backup = paths["candidate"].with_name(f"candidate_pool_backup_{utc_stamp()}.csv")
        shutil.copy2(paths["candidate"], backup)
    temporary = paths["candidate"].with_name(paths["candidate"].name + ".tmp")
    frame.to_csv(temporary, index=False)
    os.replace(temporary, paths["candidate"])
    return {
        "message": f"Imported {len(frame)} candidate rows.",
        "rows": int(len(frame)),
        "backup": str(backup) if backup else None,
        "counts": candidate_summary(frame, config),
    }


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
