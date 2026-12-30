from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import streamlit as st
import yaml

st.set_page_config(page_title="Active Learning Workbench", page_icon="🧠", layout="wide")

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
CONFIG_FILE = ROOT / "config.yaml"


def load_config() -> dict[str, Any]:
    payload = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8")) or {}
    if not isinstance(payload, dict):
        raise ValueError("config.yaml must contain a YAML mapping.")
    return payload


def workspace_paths(config: dict[str, Any]) -> dict[str, Path]:
    configured = Path(str(config.get("workspace", "data"))).expanduser()
    workspace = configured.resolve() if configured.is_absolute() else (ROOT / configured).resolve()
    return {
        "workspace": workspace,
        "candidate": workspace / "candidate_pool.csv",
        "recommendations": workspace / "recommendations.csv",
        "status": workspace / "status.yaml",
        "control": workspace / "control.yaml",
        "worker_pid": workspace / ".active_learning.pid",
        "launcher_pid": workspace / ".ui_worker.pid",
        "worker_log": workspace / "logs" / "active_learning.log",
        "ui_log": workspace / "logs" / "ui_worker.log",
    }


def read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        result = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeError, yaml.YAMLError):
        return {}
    return result if isinstance(result, dict) else {}


def atomic_write_yaml(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    os.replace(temporary, path)


def process_is_alive(pid_path: Path) -> bool:
    try:
        raw = pid_path.read_text(encoding="ascii").strip()
        pid = int(raw)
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
            "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "source": "local_dashboard",
        },
    )


def start_worker(paths: dict[str, Path]) -> tuple[bool, str]:
    if worker_is_alive(paths):
        send_control(paths, "RESUME")
        return False, "The active-learning worker is already running; resume was sent."

    paths["workspace"].mkdir(parents=True, exist_ok=True)
    paths["ui_log"].parent.mkdir(parents=True, exist_ok=True)
    send_control(paths, "START")
    command = [sys.executable, str(ROOT / "run.py")]
    creationflags = 0
    popen_options: dict[str, Any] = {}
    if os.name == "nt":
        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    else:
        popen_options["start_new_session"] = True

    with paths["ui_log"].open("a", encoding="utf-8") as log_handle:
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
    return True, f"Worker started (PID {process.pid})."


def validate_uploaded_csv(data: bytes, config: dict[str, Any]) -> pd.DataFrame:
    try:
        frame = pd.read_csv(io.BytesIO(data), dtype={str(config.get("candidate_id_column", "candidate_id")): "string"})
    except Exception as error:  # pandas provides several parser/encoding exceptions
        raise ValueError(f"Could not read the CSV: {error}") from error

    id_column = str(config.get("candidate_id_column", "candidate_id"))
    status_column = str(config.get("experiment_status_column", "experiment_status"))
    parameters = list(config.get("parameter_columns") or [])
    outcomes = list(config.get("outcome_columns") or [])
    if not parameters or not outcomes:
        raise ValueError("config.yaml must define at least one parameter and one outcome column.")

    required = [id_column, *parameters, *outcomes]
    missing = [column for column in required if column not in frame.columns]
    if missing:
        raise ValueError("Missing required columns: " + ", ".join(missing))
    if frame.empty:
        raise ValueError("The CSV has no candidate rows.")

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
        frame[status_column] = frame[status_column].fillna("NOT_STARTED").astype(str).str.strip().str.upper()
    return frame


def import_candidate_csv(upload: Any, config: dict[str, Any], paths: dict[str, Path]) -> tuple[int, Path | None]:
    frame = validate_uploaded_csv(upload.getvalue(), config)
    paths["workspace"].mkdir(parents=True, exist_ok=True)
    backup: Path | None = None
    current = paths["candidate"]
    if current.exists():
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = current.with_name(f"candidate_pool_backup_{stamp}.csv")
        shutil.copy2(current, backup)

    temporary = current.with_name(current.name + ".tmp")
    frame.to_csv(temporary, index=False)
    os.replace(temporary, current)
    return len(frame), backup


def candidate_summary(frame: pd.DataFrame, config: dict[str, Any]) -> dict[str, int]:
    id_column = str(config.get("candidate_id_column", "candidate_id"))
    status_column = str(config.get("experiment_status_column", "experiment_status"))
    outcomes = list(config.get("outcome_columns") or [])
    if status_column not in frame.columns:
        states = pd.Series(
            np.where(frame[outcomes].notna().all(axis=1), "COMPLETED", "NOT_STARTED"),
            index=frame.index,
        )
    else:
        states = frame[status_column].fillna("").astype(str).str.strip().str.upper()
        all_measured = frame[outcomes].notna().all(axis=1)
        states = states.mask(states.isin(["", "NOT_STARTED", "NOT STARTED", "PENDING", "QUEUED", "PLANNED"]) & all_measured, "COMPLETED")

    complete = states.isin(["COMPLETED", "COMPLETE", "DONE", "FINISHED", "MEASURED"])
    running = states.isin(["RUNNING", "IN_PROGRESS", "IN PROGRESS"])
    failed = states.isin(["FAILED", "ERROR"])
    skipped = states.isin(["SKIPPED", "CANCELLED", "CANCELED"])
    return {
        "total": int(len(frame)),
        "completed": int(complete.sum()),
        "running": int(running.sum()),
        "failed": int(failed.sum()),
        "skipped": int(skipped.sum()),
        "not_started": int((~(complete | running | failed | skipped)).sum()),
    }


def read_csv_if_available(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except (OSError, pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeError):
        return pd.DataFrame()


@st.fragment(run_every="5s")
def render_dashboard(config: dict[str, Any], paths: dict[str, Path]) -> None:
    status = read_yaml(paths["status"])
    candidates = read_csv_if_available(paths["candidate"])
    recommendations = read_csv_if_available(paths["recommendations"])
    alive = worker_is_alive(paths)
    counts = candidate_summary(candidates, config) if not candidates.empty else {
        "total": 0, "completed": 0, "running": 0, "failed": 0, "skipped": 0, "not_started": 0
    }
    status_counts = status.get("counts") or {}
    convergence = status.get("convergence") or {}
    model = status.get("model") or {}

    state = str(status.get("state", "NOT STARTED")).upper()
    phase = str(status.get("phase", "—")).replace("_", " ").title()
    if alive and state in {"STOPPED", "COMPLETED", "ERROR"}:
        state = "RUNNING"
    elif not alive and state in {"RUNNING", "STARTING"}:
        state = "WORKER NOT DETECTED"

    state_colors = {
        "RUNNING": "#16835d",
        "PAUSED": "#c58a1b",
        "STOPPED": "#667085",
        "COMPLETED": "#16835d",
        "ERROR": "#c0392b",
        "WORKER NOT DETECTED": "#c58a1b",
        "NOT STARTED": "#667085",
    }
    badge_color = state_colors.get(state, "#667085")

    st.markdown(
        f"""<div class="status-strip">
        <div><span class="status-dot" style="background:{badge_color}"></span><b>{state}</b>
        <span class="muted">· {phase}</span></div>
        <div class="muted">Last update: {status.get('last_updated', 'No status file yet')}</div>
        </div>""",
        unsafe_allow_html=True,
    )

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Candidate pool", f"{counts['total']:,}")
    k2.metric("Measured", f"{counts['completed']:,}")
    k3.metric("Awaiting results", f"{int(status_counts.get('awaiting_results', 0)):,}")
    k4.metric("Available", f"{int(status_counts.get('available_not_recommended', counts['not_started'])):,}")
    k5.metric("Batch size", int(config.get("batch_size", 5)))

    dashboard_tab, candidate_tab, recommendation_tab, diagnostics_tab = st.tabs(
        ["Overview", "Candidate pool", "Recommendations", "Diagnostics"]
    )

    with dashboard_tab:
        left, right = st.columns([1.45, 1])
        with left:
            st.subheader("Global uncertainty")
            history = status.get("history") or []
            if history:
                history_frame = pd.DataFrame(history)
                if "iteration" in history_frame and "global_mean_posterior_sd_standardized" in history_frame:
                    chart_data = history_frame.set_index("iteration")[["global_mean_posterior_sd_standardized"]]
                    chart_data = chart_data.rename(columns={"global_mean_posterior_sd_standardized": "Global mean posterior SD"})
                    st.line_chart(chart_data, height=270)
                else:
                    st.info("Uncertainty history is not yet available in the expected format.")
            else:
                st.info("The uncertainty trend will appear after the first successful model fit.")

            outcome_data = model.get("outcomes") or {}
            if outcome_data:
                st.markdown("**Outcome model summary**")
                metric_rows = []
                for metric, details in outcome_data.items():
                    metric_rows.append({
                        "Outcome": metric,
                        "Observations": details.get("observations", "—"),
                        "Mean posterior SD": details.get("mean_posterior_sd_standardized", np.nan),
                        "Uncertainty reduction": details.get("uncertainty_reduction_fraction", np.nan),
                    })
                metrics_frame = pd.DataFrame(metric_rows)
                st.dataframe(
                    metrics_frame.style.format({
                        "Mean posterior SD": "{:.4f}",
                        "Uncertainty reduction": "{:.1%}",
                    }, na_rep="—"),
                    use_container_width=True,
                    hide_index=True,
                )

        with right:
            st.subheader("Convergence review")
            convergence_state = str(convergence.get("status", "NOT AVAILABLE")).replace("_", " ")
            if convergence_state == "PLATEAU CANDIDATE":
                st.warning("Plateau candidate")
            elif convergence_state == "EXPLORING":
                st.success("Exploration ongoing")
            else:
                st.info("Not enough model history yet")
            reduction = convergence.get("global_uncertainty_reduction_fraction")
            if isinstance(reduction, (float, int)):
                st.metric("Global uncertainty reduction", f"{float(reduction):.1%}")
            st.write(convergence.get("interpretation", "Convergence information will appear after the first model fit."))
            st.divider()
            st.subheader("Current cycle")
            st.write(status.get("message", "Start the worker to build the initial model and propose a batch."))
            st.caption(f"Iteration: {status.get('iteration', 0)}")
            if status.get("last_error"):
                st.error(status["last_error"])

        st.subheader("Latest recommendation batch")
        if recommendations.empty:
            st.info("No recommendations yet. Start the worker after loading a candidate pool with enough measured observations.")
        else:
            latest_iteration = int(pd.to_numeric(recommendations.get("iteration", pd.Series([0])), errors="coerce").max())
            latest_batch = recommendations[pd.to_numeric(recommendations["iteration"], errors="coerce") == latest_iteration].copy()
            display_columns = [
                column for column in [
                    str(config.get("candidate_id_column", "candidate_id")),
                    "batch_order", "recommendation_status", *list(config.get("parameter_columns") or []),
                    "combined_acquisition_score", "recommended_at",
                ] if column in latest_batch.columns
            ]
            st.dataframe(latest_batch[display_columns], use_container_width=True, hide_index=True)

    with candidate_tab:
        st.subheader("Candidate pool")
        if candidates.empty:
            st.warning(f"No candidate CSV found at {paths['candidate']}.")
        else:
            status_column = str(config.get("experiment_status_column", "experiment_status"))
            if status_column in candidates.columns:
                state_options = ["All", *sorted(candidates[status_column].fillna("NOT_STARTED").astype(str).str.upper().unique())]
                selected_state = st.selectbox("Filter by experiment status", state_options)
                visible = candidates if selected_state == "All" else candidates[candidates[status_column].fillna("NOT_STARTED").astype(str).str.upper() == selected_state]
            else:
                visible = candidates
            st.dataframe(visible, use_container_width=True, hide_index=True, height=420)
            st.download_button(
                "Download candidate_pool.csv",
                data=paths["candidate"].read_bytes(),
                file_name="candidate_pool.csv",
                mime="text/csv",
            )

    with recommendation_tab:
        st.subheader("Recommendation history")
        if recommendations.empty:
            st.info("The recommendation history is empty.")
        else:
            st.dataframe(recommendations.sort_values(["iteration", "batch_order"], ascending=[False, True]), use_container_width=True, hide_index=True, height=450)
            st.download_button(
                "Download recommendations.csv",
                data=paths["recommendations"].read_bytes(),
                file_name="recommendations.csv",
                mime="text/csv",
            )

    with diagnostics_tab:
        st.subheader("Model and worker diagnostics")
        diagnostics_left, diagnostics_right = st.columns(2)
        with diagnostics_left:
            st.write("**Model**")
            st.json({key: value for key, value in model.items() if key != "baseline_posterior_sd"})
            st.write("**Convergence**")
            st.json(convergence)
        with diagnostics_right:
            st.write("**Worker status**")
            st.json({key: value for key, value in status.items() if key not in {"history", "last_recommendations", "model", "convergence"}})
            st.write("**Recent worker log**")
            log_path = paths["worker_log"] if paths["worker_log"].exists() else paths["ui_log"]
            if log_path.exists():
                lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-60:]
                st.code("\n".join(lines) if lines else "Log is empty.", language="text")
            else:
                st.caption("No worker log has been created yet.")


st.markdown(
    """
    <style>
    .block-container {padding-top: 1.6rem; padding-bottom: 2.5rem; max-width: 1500px;}
    [data-testid="stMetric"] {background: #f7f9fc; border: 1px solid #e7ebf2; padding: 14px 16px; border-radius: 12px;}
    [data-testid="stMetricLabel"] {color: #667085;}
    .status-strip {display:flex; justify-content:space-between; align-items:center; gap:1rem; padding:12px 16px; border:1px solid #e7ebf2; border-radius:12px; margin: 0.2rem 0 1.1rem 0; background: #fbfcfe;}
    .status-dot {display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:9px;}
    .muted {color:#667085; font-size:0.88rem;}
    </style>
    """,
    unsafe_allow_html=True,
)

try:
    CONFIG = load_config()
    PATHS = workspace_paths(CONFIG)
except Exception as error:
    st.error(f"Could not load configuration: {error}")
    st.stop()

st.title("Active Learning Workbench")
st.caption("CSV-driven global uncertainty reduction · Ax / BoTorch · local workspace")

with st.sidebar:
    st.header("Workspace")
    st.caption(str(PATHS["workspace"]))
    worker_alive = worker_is_alive(PATHS)
    if worker_alive:
        st.success("Worker process detected")
    else:
        st.info("Worker is not running")

    st.divider()
    st.header("Worker controls")
    if st.button("▶  Start / Resume", use_container_width=True, type="primary"):
        try:
            launched, message = start_worker(PATHS)
            st.session_state["control_message"] = message
            st.session_state["control_kind"] = "success"
        except Exception as error:
            st.session_state["control_message"] = f"Could not start worker: {error}"
            st.session_state["control_kind"] = "error"
    control_col1, control_col2 = st.columns(2)
    with control_col1:
        if st.button("Ⅱ  Pause", use_container_width=True):
            send_control(PATHS, "PAUSE")
            st.session_state["control_message"] = "Pause command sent."
            st.session_state["control_kind"] = "info"
    with control_col2:
        if st.button("■  Stop", use_container_width=True):
            send_control(PATHS, "STOP")
            st.session_state["control_message"] = "Stop command sent. The worker exits at its next polling check."
            st.session_state["control_kind"] = "info"

    if st.session_state.get("control_message"):
        kind = st.session_state.get("control_kind", "info")
        getattr(st, kind)(st.session_state["control_message"])

    st.divider()
    st.header("Candidate data")
    st.caption("Import a complete candidate-pool CSV, including all candidate rows and any results measured so far.")
    upload = st.file_uploader("Choose candidate_pool.csv", type=["csv"], key="candidate_csv_upload")
    if st.button("Validate & replace candidate pool", use_container_width=True, disabled=upload is None):
        try:
            row_count, backup = import_candidate_csv(upload, CONFIG, PATHS)
            st.success(f"Imported {row_count} candidates.")
            if backup:
                st.caption(f"Previous file backed up as {backup.name}")
        except Exception as error:
            st.error(f"Import failed: {error}")

    if PATHS["candidate"].exists():
        st.download_button(
            "Download current candidate CSV",
            data=PATHS["candidate"].read_bytes(),
            file_name="candidate_pool.csv",
            mime="text/csv",
            use_container_width=True,
        )

    st.divider()
    with st.expander("Current configuration", expanded=False):
        st.write("**Candidate ID**", CONFIG.get("candidate_id_column", "candidate_id"))
        st.write("**Parameters**", CONFIG.get("parameter_columns", []))
        st.write("**Outcomes**", CONFIG.get("outcome_columns", []))
        st.write("**Minimum observations / outcome**", CONFIG.get("minimum_observations_per_metric", 8))
        st.write("**Rolling batch size**", CONFIG.get("batch_size", 5))
        st.caption("Edit config.yaml and restart the dashboard to change model settings or column names.")

    st.caption("The worker never edits candidate_pool.csv. Update results through your measurement workflow, then import the updated full CSV here.")

render_dashboard(CONFIG, PATHS)
