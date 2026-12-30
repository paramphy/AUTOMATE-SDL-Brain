from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import torch
import yaml

from ax.api.client import Client
from ax.api.configs import RangeParameterConfig
from .models.registry import create_model_adapter
from .paths import resolve_workspace_paths

LOGGER = logging.getLogger(__name__)

COMPLETE_STATES = {"COMPLETED", "COMPLETE", "DONE", "FINISHED", "MEASURED"}
RUNNING_STATES = {"RUNNING", "IN_PROGRESS", "IN PROGRESS"}
FAILED_STATES = {"FAILED", "ERROR"}
SKIPPED_STATES = {"SKIPPED", "CANCELLED", "CANCELED"}
NOT_STARTED_STATES = {"", "NOT_STARTED", "NOT STARTED", "PENDING", "QUEUED", "PLANNED"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def atomic_write_yaml(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        yaml.safe_dump(payload, stream, sort_keys=False, allow_unicode=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeError, yaml.YAMLError):
        LOGGER.exception("Could not read YAML file %s", path)
        return {}
    return loaded if isinstance(loaded, dict) else {}


def atomic_write_csv(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    frame.to_csv(temporary, index=False)
    os.replace(temporary, path)


class ActiveLearningEngine:
    """CSV-driven, rolling-batch global-uncertainty active learner.

    `candidate_pool.csv` is the source of truth and is never modified by this
    class. The engine writes only recommendations, control and status files.
    """

    def __init__(self, config: dict[str, Any], project_root: Path):
        self.config = config
        self.project_root = project_root.resolve()
        resolved_paths = resolve_workspace_paths(self.project_root, config)
        self.workspace = resolved_paths["workspace"]
        self.candidate_file = resolved_paths["candidate"]
        self.recommendation_file = resolved_paths["recommendations"]
        self.status_file = resolved_paths["status"]
        self.control_file = resolved_paths["control"]
        self.log_dir = self.workspace / "logs"
        self.log_file = resolved_paths["worker_log"]
        self.pid_file = resolved_paths["worker_pid"]

        self.id_column = str(config.get("candidate_id_column", "candidate_id"))
        self.status_column = str(config.get("experiment_status_column", "experiment_status"))
        self.parameter_columns = list(config.get("parameter_columns") or [])
        self.outcome_columns = list(config.get("outcome_columns") or [])

        model_config = config.get("model") or {}
        if isinstance(model_config, str):
            model_config = {"name": model_config}
        if not isinstance(model_config, dict):
            raise ValueError("model must be a YAML mapping with name, plugin, and options.")
        self.model_config = dict(model_config)
        self.model_name = str(self.model_config.get("name", "exact_gp")).strip().lower()
        self.model_options = self.model_config.get("options") or {}
        if not isinstance(self.model_options, dict):
            raise ValueError("model.options must be a YAML mapping.")
        self.model_adapter = create_model_adapter(self.model_config)
        self.model_display_name = self.model_adapter.display_name
        self.acquisition_name = self.model_adapter.acquisition_name
        self.score_prefix = self.model_adapter.score_prefix

        if not self.parameter_columns:
            raise ValueError("config.yaml must define at least one parameter_columns entry.")
        if not self.outcome_columns:
            raise ValueError("config.yaml must define at least one outcome_columns entry.")
        if len(set(self.parameter_columns)) != len(self.parameter_columns):
            raise ValueError("parameter_columns contains duplicate names.")
        if len(set(self.outcome_columns)) != len(self.outcome_columns):
            raise ValueError("outcome_columns contains duplicate names.")
        if self.id_column in self.parameter_columns or self.id_column in self.outcome_columns:
            raise ValueError("The candidate ID column cannot also be a parameter or outcome.")

        self.minimum_observations = max(3, int(config.get("minimum_observations_per_metric", 8)))
        self.batch_size = max(1, int(config.get("batch_size", 5)))
        self.poll_seconds = max(2.0, float(config.get("poll_interval_seconds", 10)))
        self.score_chunk_size = max(1, int(config.get("score_chunk_size", 16)))
        self.seed = int(config.get("random_seed", 20261230))
        self.convergence_window = max(3, int(config.get("convergence_window", 4)))
        self.plateau_relative_change = max(0.0, float(config.get("plateau_relative_change", 0.01)))

        # CPU-only operation keeps the local installation reproducible and avoids
        # requiring CUDA on a laboratory control PC.
        torch.set_default_dtype(torch.double)
        torch.set_num_threads(max(1, int(config.get("cpu_threads", 1))))
        torch.manual_seed(self.seed)
        np.random.seed(self.seed)

    # ------------------------------------------------------------------
    # CSV input and experiment state
    # ------------------------------------------------------------------
    def load_candidate_pool(self) -> pd.DataFrame:
        if not self.candidate_file.is_file():
            raise FileNotFoundError(
                f"Candidate file not found: {self.candidate_file}. "
                "Select the CSV in the dashboard or set candidate_csv_path in config.local.yaml."
            )

        frame = pd.read_csv(self.candidate_file, dtype={self.id_column: "string"})
        required = [self.id_column, *self.parameter_columns, *self.outcome_columns]
        missing = [name for name in required if name not in frame.columns]
        if missing:
            raise ValueError("candidate_pool.csv is missing columns: " + ", ".join(missing))
        if frame.empty:
            raise ValueError("candidate_pool.csv contains no candidates.")

        ids = frame[self.id_column]
        if ids.isna().any() or ids.astype(str).str.strip().eq("").any():
            raise ValueError(f"Every row needs a non-empty {self.id_column}.")
        frame[self.id_column] = ids.astype(str).str.strip()
        duplicated = frame[self.id_column].duplicated(keep=False)
        if duplicated.any():
            examples = frame.loc[duplicated, self.id_column].head(8).tolist()
            raise ValueError(f"Candidate IDs must be unique. Duplicates include: {examples}")

        for column in [*self.parameter_columns, *self.outcome_columns]:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")

        bad_parameters = frame[self.parameter_columns].isna().any(axis=1)
        if bad_parameters.any():
            bad_ids = frame.loc[bad_parameters, self.id_column].head(8).tolist()
            raise ValueError(
                "All input parameters must be numeric and populated. Invalid candidates: "
                + ", ".join(bad_ids)
            )
        input_values = frame[self.parameter_columns].to_numpy(dtype=float)
        if not np.isfinite(input_values).all():
            raise ValueError("Input parameters contain infinity or non-finite values.")

        # Outcome cells may be blank or NaN while an experiment has not yet run.
        for column in self.outcome_columns:
            values = frame[column].to_numpy(dtype=float)
            if np.isinf(values).any():
                raise ValueError(f"Outcome column {column} contains infinity.")

        return frame.reset_index(drop=True)

    def candidate_states(self, frame: pd.DataFrame) -> pd.Series:
        all_outcomes_present = frame[self.outcome_columns].notna().all(axis=1)
        if self.status_column not in frame.columns:
            return pd.Series(
                np.where(all_outcomes_present, "COMPLETED", "NOT_STARTED"),
                index=frame.index,
                dtype="string",
            )

        states = (
            frame[self.status_column]
            .fillna("")
            .astype(str)
            .str.strip()
            .str.upper()
        )
        # Empty/not-started states with all outcomes populated can safely be
        # inferred as completed. Explicit RUNNING/FAILED/SKIPPED states remain.
        infer_complete = states.isin(NOT_STARTED_STATES) & all_outcomes_present
        return states.mask(infer_complete, "COMPLETED")

    def summarize_candidates(self, frame: pd.DataFrame) -> dict[str, int]:
        states = self.candidate_states(frame)
        completed = states.isin(COMPLETE_STATES)
        running = states.isin(RUNNING_STATES)
        failed = states.isin(FAILED_STATES)
        skipped = states.isin(SKIPPED_STATES)
        return {
            "total_candidates": int(len(frame)),
            "completed": int(completed.sum()),
            "running": int(running.sum()),
            "failed": int(failed.sum()),
            "skipped": int(skipped.sum()),
            "not_started": int((~(completed | running | failed | skipped)).sum()),
        }

    def metric_training_frame(self, frame: pd.DataFrame, metric: str) -> pd.DataFrame:
        mask = frame[metric].notna()
        if self.status_column in frame.columns:
            states = self.candidate_states(frame)
            mask &= states.isin(COMPLETE_STATES)
        return frame.loc[mask].copy()

    # ------------------------------------------------------------------
    # Recommendations and Ax trial ledger
    # ------------------------------------------------------------------
    def read_recommendations(self) -> pd.DataFrame:
        if not self.recommendation_file.is_file():
            return pd.DataFrame()
        try:
            return pd.read_csv(
                self.recommendation_file,
                dtype={self.id_column: "string"},
            ).fillna({"recommendation_status": "RECOMMENDED"})
        except pd.errors.EmptyDataError:
            return pd.DataFrame()

    def reconcile_recommendations(
        self,
        recommendations: pd.DataFrame,
        candidates: pd.DataFrame,
    ) -> pd.DataFrame:
        if recommendations.empty:
            return recommendations
        candidate_state_by_id = dict(
            zip(candidates[self.id_column].astype(str), self.candidate_states(candidates).astype(str))
        )
        updated = recommendations.copy()
        if "recommendation_status" not in updated.columns:
            updated["recommendation_status"] = "RECOMMENDED"

        for index, row in updated.iterrows():
            candidate_id = str(row[self.id_column])
            state = candidate_state_by_id.get(candidate_id)
            if state in COMPLETE_STATES:
                updated.at[index, "recommendation_status"] = "COMPLETED"
            elif state in RUNNING_STATES:
                updated.at[index, "recommendation_status"] = "RUNNING"
            elif state in FAILED_STATES:
                updated.at[index, "recommendation_status"] = "FAILED"
            elif state in SKIPPED_STATES:
                updated.at[index, "recommendation_status"] = "SKIPPED"
        return updated

    def create_ax_ledger(self, candidates: pd.DataFrame) -> Client:
        """Reconstruct a small Ax experiment/ledger from CSV observations.

        The CSV is canonical and durable. Ax is rebuilt from its completed rows
        every iteration, so the user does not have to maintain a second database.
        """
        active_parameters = [
            column for column in self.parameter_columns
            if candidates[column].nunique(dropna=True) > 1
        ]
        if not active_parameters:
            raise ValueError("At least one parameter must vary in the candidate pool.")

        parameter_configs = []
        for name in active_parameters:
            lower = float(candidates[name].min())
            upper = float(candidates[name].max())
            parameter_configs.append(
                RangeParameterConfig(
                    name=name,
                    parameter_type="float",
                    bounds=(lower, upper),
                )
            )

        client = Client(random_seed=self.seed)
        client.configure_experiment(
            name="Standalone_Active_Learning",
            parameters=parameter_configs,
            description=(
                "CSV-driven active learning. Ax stores completed trial records; "
                "the configured outcome-model adapter proposes candidates by global uncertainty reduction."
            ),
            owner="Local user",
        )
        client.configure_tracking_metrics(self.outcome_columns)

        states = self.candidate_states(candidates)
        fully_measured = candidates[self.outcome_columns].notna().all(axis=1)
        completed = candidates.loc[states.isin(COMPLETE_STATES) & fully_measured]
        for _, row in completed.iterrows():
            parameters = {name: float(row[name]) for name in active_parameters}
            raw_data = {name: float(row[name]) for name in self.outcome_columns}
            trial_index = client.attach_trial(
                parameters=parameters,
                arm_name="candidate_" + str(row[self.id_column]),
            )
            client.complete_trial(trial_index=trial_index, raw_data=raw_data)
        return client

    def ax_completed_trial_count(self, client: Client) -> int:
        try:
            summary = client.summarize(trial_statuses=["completed"])
            return int(len(summary))
        except Exception:
            LOGGER.exception("Could not summarize the Ax trial ledger.")
            return 0

    # ------------------------------------------------------------------
    # Gaussian processes and global uncertainty acquisition
    # ------------------------------------------------------------------
    def fit_outcome_models(
        self,
        candidates: pd.DataFrame,
    ) -> tuple[dict[str, dict[str, Any]], torch.Tensor, list[str]]:
        active_parameters = [
            column for column in self.parameter_columns
            if candidates[column].nunique(dropna=True) > 1
        ]
        if not active_parameters:
            raise ValueError("At least one parameter must vary in the candidate pool.")

        x_raw = torch.tensor(
            candidates[active_parameters].to_numpy(dtype=float),
            dtype=torch.double,
        )
        lower = x_raw.min(dim=0).values
        upper = x_raw.max(dim=0).values
        x_all = (x_raw - lower) / (upper - lower)

        models: dict[str, dict[str, Any]] = {}
        observation_counts: dict[str, int] = {}
        for metric in self.outcome_columns:
            observed = self.metric_training_frame(candidates, metric)
            observation_counts[metric] = int(len(observed))
            if len(observed) < self.minimum_observations:
                continue

            row_indices = observed.index.to_list()
            train_x = x_all[row_indices]
            y = torch.tensor(
                observed[metric].to_numpy(dtype=float),
                dtype=torch.double,
            ).reshape(-1, 1)
            y_mean = y.mean(dim=0)
            y_std = y.std(dim=0, unbiased=False).clamp_min(1e-8)
            train_y = (y - y_mean) / y_std

            model = self.model_adapter.fit(train_x, train_y)
            posterior_variance = torch.as_tensor(
                self.model_adapter.posterior_variance(model, x_all),
                dtype=x_all.dtype,
                device=x_all.device,
            )
            if not torch.isfinite(posterior_variance).all():
                raise ValueError(
                    f"Model '{self.model_name}' returned non-finite posterior variances "
                    f"for outcome '{metric}'."
                )
            mean_posterior_sd = float(
                posterior_variance.clamp_min(1e-12).sqrt().mean().item()
            )

            models[metric] = {
                "model": model,
                "observations": int(len(observed)),
                "mean_posterior_sd": mean_posterior_sd,
            }

        if len(models) != len(self.outcome_columns):
            missing = {
                metric: observation_counts.get(metric, 0)
                for metric in self.outcome_columns
                if metric not in models
            }
            raise InsufficientObservationsError(missing)

        return models, x_all, active_parameters

    def score_candidates(
        self,
        models: dict[str, dict[str, Any]],
        x_all: torch.Tensor,
        candidate_positions: list[int],
    ) -> pd.DataFrame:
        """Select a rolling batch greedily, conditioning each pick on X_pending.

        Each model adapter builds its acquisition using the complete candidate
        pool as integration points. The same acquisition is used for each
        outcome, with already selected batch members passed as X_pending.
        """
        if not candidate_positions:
            return pd.DataFrame()

        integration_points = x_all.unsqueeze(0)
        acquisitions = {
            metric: self.model_adapter.build_acquisition(
                model=models[metric]["model"],
                integration_points=integration_points,
            )
            for metric in self.outcome_columns
        }
        for metric, acquisition in acquisitions.items():
            if not callable(acquisition) or not callable(getattr(acquisition, "set_X_pending", None)):
                raise TypeError(
                    f"Model '{self.model_name}' returned an invalid acquisition for '{metric}'. "
                    "It must be callable and provide set_X_pending(X)."
                )

        remaining = list(candidate_positions)
        selected_rows: list[dict[str, Any]] = []
        x_pending: torch.Tensor | None = None
        take = min(self.batch_size, len(remaining))

        for batch_order in range(1, take + 1):
            candidate_x = x_all[remaining]
            metric_scores: dict[str, list[float]] = {}

            for metric, acquisition in acquisitions.items():
                acquisition.set_X_pending(x_pending)
                scores_for_metric: list[float] = []
                with torch.no_grad():
                    for start in range(0, len(candidate_x), self.score_chunk_size):
                        chunk = candidate_x[start : start + self.score_chunk_size].unsqueeze(1)
                        values = acquisition(chunk).reshape(-1).detach().cpu().numpy()
                        scores_for_metric.extend(float(value) for value in values)
                metric_scores[metric] = scores_for_metric

            score_matrix = np.asarray(
                [metric_scores[name] for name in self.outcome_columns],
                dtype=float,
            )
            combined_scores = np.nanmean(score_matrix, axis=0)
            combined_scores = np.nan_to_num(
                combined_scores,
                nan=-np.inf,
                posinf=-np.inf,
                neginf=-np.inf,
            )
            if not np.isfinite(combined_scores).any():
                raise RuntimeError("The acquisition function returned no finite candidate scores.")

            best_local = int(np.argmax(combined_scores))
            candidate_position = remaining.pop(best_local)
            row: dict[str, Any] = {
                "candidate_position": candidate_position,
                "batch_order": batch_order,
                "combined_acquisition_score": float(combined_scores[best_local]),
            }
            for metric in self.outcome_columns:
                row[f"{self.score_prefix}_{metric}"] = float(metric_scores[metric][best_local])
            selected_rows.append(row)

            selected_x = x_all[candidate_position].unsqueeze(0)
            x_pending = selected_x if x_pending is None else torch.cat([x_pending, selected_x], dim=0)

        return pd.DataFrame(selected_rows)

    # ------------------------------------------------------------------
    # Status and rolling loop
    # ------------------------------------------------------------------
    def build_model_status(
        self,
        models: dict[str, dict[str, Any]],
        previous_status: dict[str, Any],
        completed_count: int,
    ) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
        previous_model = previous_status.get("model") or {}
        old_baseline = previous_model.get("baseline_posterior_sd") or {}
        current = {
            metric: float(models[metric]["mean_posterior_sd"])
            for metric in self.outcome_columns
        }
        baseline = {
            metric: float(old_baseline.get(metric, current[metric]))
            for metric in self.outcome_columns
        }

        outcome_status: dict[str, Any] = {}
        reductions: list[float] = []
        for metric in self.outcome_columns:
            initial = max(baseline[metric], 1e-12)
            reduction = 1.0 - current[metric] / initial
            reductions.append(reduction)
            outcome_status[metric] = {
                "observations": int(models[metric]["observations"]),
                "mean_posterior_sd_standardized": current[metric],
                "baseline_posterior_sd_standardized": initial,
                "uncertainty_reduction_fraction": float(reduction),
            }

        global_sd = float(np.mean(list(current.values())))
        global_reduction = float(np.mean(reductions))
        history = list(previous_status.get("history") or [])
        iteration = int(previous_status.get("iteration", 0)) + 1
        history.append({
            "iteration": iteration,
            "completed_experiments": int(completed_count),
            "global_mean_posterior_sd_standardized": global_sd,
            "global_uncertainty_reduction_fraction": global_reduction,
            "outcomes": current,
        })
        history = history[-200:]

        plateau = False
        if len(history) >= self.convergence_window:
            recent = [
                float(row["global_mean_posterior_sd_standardized"])
                for row in history[-self.convergence_window :]
            ]
            fractional_changes = [
                (recent[index - 1] - recent[index]) / max(recent[index - 1], 1e-12)
                for index in range(1, len(recent))
            ]
            plateau = all(
                0.0 <= change < self.plateau_relative_change
                for change in fractional_changes
            )

        convergence = {
            "status": "PLATEAU_CANDIDATE" if plateau else "EXPLORING",
            "plateau_candidate": bool(plateau),
            "global_uncertainty_reduction_fraction": global_reduction,
            "interpretation": (
                "Recent global uncertainty reductions are small. Review the model and "
                "scientific coverage before deciding to stop."
                if plateau
                else "Global uncertainty is still being reduced; continue rolling exploration."
            ),
        }
        model_status = {
            "name": self.model_name,
            "type": self.model_display_name,
            "acquisition_function": self.acquisition_name,
            "options": self.model_options,
            "outcomes": outcome_status,
            "baseline_posterior_sd": baseline,
        }
        return model_status, convergence, history

    def read_control_command(self) -> str:
        command = str(read_yaml(self.control_file).get("command", "START")).strip().upper()
        if command in {"START", "RESUME", "PAUSE", "STOP"}:
            return command
        return "START"

    def write_status(self, previous: dict[str, Any], **updates: Any) -> dict[str, Any]:
        payload = dict(previous)
        payload.update(updates)
        payload["last_updated"] = utc_now()
        payload["workspace"] = str(self.workspace)
        payload["files"] = {
            "candidate_pool": str(self.candidate_file),
            "recommendations": str(self.recommendation_file),
            "status": str(self.status_file),
            "control": str(self.control_file),
            "log": str(self.log_file),
        }
        atomic_write_yaml(self.status_file, payload)
        return payload

    def run_cycle(self, previous_status: dict[str, Any]) -> dict[str, Any]:
        candidates = self.load_candidate_pool()
        counts = self.summarize_candidates(candidates)

        recommendations = self.read_recommendations()
        reconciled = self.reconcile_recommendations(recommendations, candidates)
        if not reconciled.equals(recommendations):
            atomic_write_csv(reconciled, self.recommendation_file)
        recommendations = reconciled

        if not recommendations.empty and "recommendation_status" in recommendations.columns:
            pending = recommendations[
                recommendations["recommendation_status"].astype(str).str.upper().isin(
                    {"RECOMMENDED", "RUNNING"}
                )
            ].copy()
        else:
            pending = pd.DataFrame()

        recommended_waiting = (
            pending.loc[
                pending["recommendation_status"].astype(str).str.upper() == "RECOMMENDED",
                self.id_column,
            ].astype(str).nunique()
            if not pending.empty and self.id_column in pending.columns
            else 0
        )
        status_counts = {
            **counts,
            "recommended_total": (
                int(recommendations[self.id_column].astype(str).nunique())
                if not recommendations.empty and self.id_column in recommendations.columns
                else 0
            ),
            "awaiting_results": int(len(pending)),
            "available_not_recommended": max(0, counts["not_started"] - recommended_waiting),
        }

        status = dict(previous_status)
        status.update({
            "state": "RUNNING",
            "phase": "CHECKING_DATA",
            "counts": status_counts,
            "last_error": None,
        })

        if not pending.empty:
            status["phase"] = "WAITING_FOR_RESULTS"
            status["message"] = (
                "Waiting for the current recommendation batch. Update candidate_pool.csv "
                "with measured outcomes and experiment_status before another batch is selected."
            )
            return self.write_status(previous_status, **status)

        states = self.candidate_states(candidates)
        metric_counts = {
            metric: int(len(self.metric_training_frame(candidates, metric)))
            for metric in self.outcome_columns
        }
        if any(count < self.minimum_observations for count in metric_counts.values()):
            status["phase"] = "WAITING_FOR_DATA"
            status["model"] = {
                **(previous_status.get("model") or {}),
                "name": self.model_name,
                "type": self.model_display_name,
                "acquisition_function": self.acquisition_name,
                "options": self.model_options,
                "observations": metric_counts,
                "minimum_observations_per_metric": self.minimum_observations,
            }
            status["message"] = (
                f"Waiting for at least {self.minimum_observations} usable observations "
                "for every configured outcome."
            )
            return self.write_status(previous_status, **status)

        previously_recommended = (
            set(recommendations[self.id_column].astype(str).tolist())
            if not recommendations.empty and self.id_column in recommendations.columns
            else set()
        )
        excluded = states.isin(COMPLETE_STATES | RUNNING_STATES | FAILED_STATES | SKIPPED_STATES)
        available_mask = ~excluded & ~candidates[self.id_column].astype(str).isin(previously_recommended)
        candidate_positions = candidates.index[available_mask].tolist()

        if not candidate_positions:
            status.update({
                "state": "COMPLETED",
                "phase": "POOL_EXHAUSTED",
                "message": "No eligible unmeasured candidates remain in candidate_pool.csv.",
            })
            return self.write_status(previous_status, **status)

        ax_client = self.create_ax_ledger(candidates)
        models, x_all, active_parameters = self.fit_outcome_models(candidates)
        model_status, convergence, history = self.build_model_status(
            models,
            previous_status,
            completed_count=counts["completed"],
        )
        model_status["active_parameters"] = active_parameters
        model_status["fixed_parameters"] = [
            name for name in self.parameter_columns if name not in active_parameters
        ]

        scored = self.score_candidates(models, x_all, candidate_positions)
        iteration = int(previous_status.get("iteration", 0)) + 1
        recommended_at = utc_now()
        new_rows: list[dict[str, Any]] = []
        for _, score in scored.iterrows():
            position = int(score["candidate_position"])
            candidate = candidates.iloc[position]
            row: dict[str, Any] = {
                self.id_column: str(candidate[self.id_column]),
                "iteration": iteration,
                "batch_order": int(score["batch_order"]),
                "recommendation_status": "RECOMMENDED",
                "combined_acquisition_score": float(score["combined_acquisition_score"]),
                "recommended_at": recommended_at,
            }
            for metric in self.outcome_columns:
                row[f"{self.score_prefix}_{metric}"] = float(score[f"{self.score_prefix}_{metric}"])
            for parameter in self.parameter_columns:
                row[parameter] = float(candidate[parameter])
            new_rows.append(row)

        additions = pd.DataFrame(new_rows)
        merged = (
            pd.concat([recommendations, additions], ignore_index=True)
            if not recommendations.empty
            else additions
        )
        atomic_write_csv(merged, self.recommendation_file)

        status.update({
            "state": "RUNNING",
            "phase": "WAITING_FOR_RESULTS",
            "iteration": iteration,
            "model": model_status,
            "convergence": convergence,
            "history": history,
            "counts": {
                **counts,
                "recommended_total": int(merged[self.id_column].astype(str).nunique()),
                "awaiting_results": int(len(new_rows)),
                "available_not_recommended": max(0, counts["not_started"] - len(new_rows)),
            },
            "ax_completed_trials": self.ax_completed_trial_count(ax_client),
            "last_recommendations": new_rows,
            "message": (
                f"Recommended {len(new_rows)} candidates in iteration {iteration}. "
                "Waiting for their results before selecting the next batch."
            ),
        })
        return self.write_status(previous_status, **status)

    def run(self, once: bool = False) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        LOGGER.info("Active-learning process started, PID=%s", os.getpid())
        self.pid_file.write_text(str(os.getpid()), encoding="ascii")

        status = read_yaml(self.status_file)
        status.setdefault("state", "STARTING")
        status.setdefault("phase", "STARTING")
        status.setdefault("iteration", 0)
        status.setdefault("history", [])
        self.write_status(status, **status)

        try:
            while True:
                command = self.read_control_command()
                if command == "STOP":
                    self.write_status(
                        status,
                        state="STOPPED",
                        phase="STOPPED",
                        message="Stopped by local operator. CSV results and recommendations are preserved.",
                    )
                    LOGGER.info("Stopped by operator.")
                    return
                if command == "PAUSE":
                    status = self.write_status(
                        status,
                        state="PAUSED",
                        phase="PAUSED",
                        message="Paused by local operator. No new recommendations will be generated.",
                    )
                    if once:
                        return
                    time.sleep(self.poll_seconds)
                    continue

                try:
                    status = self.run_cycle(status)
                    LOGGER.info(
                        "Cycle complete: state=%s phase=%s iteration=%s",
                        status.get("state"),
                        status.get("phase"),
                        status.get("iteration", 0),
                    )
                except InsufficientObservationsError as error:
                    status = self.write_status(
                        status,
                        state="RUNNING",
                        phase="WAITING_FOR_DATA",
                        model={
                            **(status.get("model") or {}),
                            "name": self.model_name,
                            "type": self.model_display_name,
                            "acquisition_function": self.acquisition_name,
                            "options": self.model_options,
                            "observations": error.counts,
                            "minimum_observations_per_metric": self.minimum_observations,
                        },
                        last_error=None,
                        message="Waiting for sufficient measurements for each configured outcome.",
                    )
                except Exception as error:
                    LOGGER.exception("Active-learning cycle failed.")
                    status = self.write_status(
                        status,
                        state="ERROR",
                        phase="ERROR",
                        last_error=f"{type(error).__name__}: {error}",
                        message="The active-learning worker encountered an error. Check logs/active_learning.log.",
                    )

                if once or status.get("state") in {"COMPLETED", "ERROR"}:
                    return
                time.sleep(self.poll_seconds)
        finally:
            try:
                self.pid_file.unlink(missing_ok=True)
            except OSError:
                LOGGER.exception("Could not remove active-learning PID file.")


class InsufficientObservationsError(Exception):
    def __init__(self, counts: dict[str, int]):
        self.counts = counts
        super().__init__("Not enough completed observations for one or more outcomes.")
