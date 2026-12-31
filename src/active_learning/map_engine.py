"""Active learning on whole films. Reuses the table engine's loop, files and controls."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .engine import COMPLETE_STATES, LOGGER, RUNNING_STATES, ActiveLearningEngine
from .maps import (
    MAP_OUTCOME, PROBLEM_COLUMN, InputScale, MapSettings, apply_maps_mode, expected_composition,
    group_spectra, load_results, results_path,
)
from .phase_gp import PhaseGP

MODEL_FILENAME = "phase_model.npz"


class MapEngine(ActiveLearningEngine):
    """k-means groups the spectra, a GP learns which conditions give which group, and the next films
    are those whose whole composition range is expected to teach the GP most."""

    def __init__(self, config: dict[str, Any], project_root: Path):
        super().__init__(apply_maps_mode(config), project_root)
        self.maps = MapSettings.from_config(config)
        self.model_name = "phase_map"
        self.model_display_name = "GP classifier on film maps (Matern 5/2)"
        self.acquisition_name = "Mean information per film (BALD)"
        self.score_prefix = "information"
        self.model_options = {}
        self.problems: list[str] = []
        self.group_note = ""

    def load_candidate_pool(self) -> pd.DataFrame:
        frame = super().load_candidate_pool()
        self.problems = [text for text in frame[PROBLEM_COLUMN] if text]
        for text in self.problems:
            LOGGER.warning("Results file not used: %s", text)
        return frame

    def run_cycle(self, previous_status: dict[str, Any]) -> dict[str, Any]:
        self.group_note = ""
        status = super().run_cycle(previous_status)
        if self.group_note:
            LOGGER.warning(self.group_note.strip())
            status = self.write_status(status, message=f"{status.get('message', '')}{self.group_note}")
        if self.problems:
            status = self.write_status(status, message=(
                f"{status.get('message', '')} {len(self.problems)} results file(s) could not be used: "
                + "; ".join(self.problems[:3])))
        return status

    # The table engine's Ax ledger needs one number per experiment, which a map does not have.
    def create_ax_ledger(self, candidates: pd.DataFrame) -> int:
        return int(len(self.metric_training_frame(candidates, MAP_OUTCOME)))

    def ax_completed_trial_count(self, client: int) -> int:
        return client

    def fit_outcome_models(self, candidates: pd.DataFrame):
        measured = self.metric_training_frame(candidates, MAP_OUTCOME)
        scale = InputScale(self.maps, candidates)
        films, rows = [], []
        for _, film in measured.iterrows():
            result = load_results(results_path(self.campaign_path, film["data_path"], self.maps.results_file))
            if isinstance(result, str):
                raise ValueError(f"A results file changed while it was being read: {result}")
            films.append(result)
            rows.append(scale.rows(film, result["composition"]))
        labels, groups, silhouettes = group_spectra(films, self.maps.groups, seed=self.seed)
        model = PhaseGP(groups, seed=self.seed).fit(
            np.concatenate(rows), np.concatenate(labels), self.maps.points_per_film * len(films))

        # Remaining information, averaged over everything the candidate pool could reach.
        pool = candidates.sample(min(300, len(candidates)), random_state=self.seed)
        left = model.information(np.concatenate(
            [scale.rows(film, expected_composition(self.maps, film))[::3] for _, film in pool.iterrows()]))
        self.scale, self.groups = scale, groups
        self.save_model(model, scale, groups, measured, films)
        LOGGER.info("k-means found %s groups on %s films; silhouettes %s", groups, len(films), silhouettes)
        fitted = {MAP_OUTCOME: {"model": model, "observations": len(films),
                                "mean_posterior_sd": max(float(left.mean()), 1e-9)}}
        return fitted, candidates, scale.names

    def score_candidates(self, models, x_all: pd.DataFrame, candidate_positions: list[int]) -> pd.DataFrame:
        if not candidate_positions:
            return pd.DataFrame()
        model: PhaseGP = models[MAP_OUTCOME]["model"]
        points, owner = [], []
        for order, position in enumerate(candidate_positions):
            film = x_all.iloc[position]
            composition = expected_composition(self.maps, film)
            composition = composition[np.linspace(0, len(composition) - 1, min(25, len(composition))).astype(int)]
            points.append(self.scale.rows(film, composition)); owner.append(np.full(len(composition), order))
        owner = np.concatenate(owner)
        value = np.bincount(owner, model.information(np.concatenate(points))) / np.bincount(owner)

        def place(position: int) -> np.ndarray:
            film = x_all.iloc[position]
            return self.scale.rows(film, np.array([film[self.maps.composition_name]]))[0] / model.lengths

        where = np.array([place(position) for position in candidate_positions])
        score = value.copy()
        # Stay away from films that are already running, then from each film picked in this batch.
        states = self.candidate_states(x_all)
        for position in np.flatnonzero(states.isin(RUNNING_STATES - COMPLETE_STATES)):
            score *= 1 - np.exp(-0.5 * ((where - place(int(position))) ** 2).sum(1))
        picked = []
        for batch_order in range(1, min(self.batch_size, len(candidate_positions)) + 1):
            best = int(np.argmax(score))
            picked.append({"candidate_position": candidate_positions[best], "batch_order": batch_order,
                           "combined_acquisition_score": float(max(score[best], 0.0)),
                           f"{self.score_prefix}_{MAP_OUTCOME}": float(value[best])})
            score *= 1 - np.exp(-0.5 * ((where - where[best]) ** 2).sum(1))
            score[best] = -np.inf
        return pd.DataFrame(picked)

    def build_model_status(self, models, previous_status, completed_count):
        model_status, convergence, history = super().build_model_status(models, previous_status, completed_count)
        model_status["groups"] = int(self.groups)
        before = int((previous_status.get("model") or {}).get("groups") or 0)
        self.group_note = "" if self.groups >= before else (
            f" The number of k-means groups fell from {before} to {self.groups}: two phases may have been merged."
            " Compare the maps, and set maps.groups if needed.")
        if not convergence["plateau_candidate"]:
            convergence["interpretation"] = (
                "Keep exploring. In maps mode the uncertainty figure is the average information still to be "
                "gained; it can rise when a new group appears.")
        return model_status, convergence, history

    def save_model(self, model: PhaseGP, scale: InputScale, groups: int, measured: pd.DataFrame, films) -> None:
        """For phase_diagram.py. Plain arrays: safe to open and to share."""
        info = {"names": scale.names, "low": scale.low, "high": scale.high, "log": scale.log, "groups": groups,
                "films": [{**{n: float(film[n]) for n in scale.names},
                           "from": float(result["composition"].min()), "to": float(result["composition"].max())}
                          for (_, film), result in zip(measured.iterrows(), films)]}
        path = self.workspace / MODEL_FILENAME
        temporary = path.with_name(path.name + ".tmp")
        with temporary.open("wb") as stream:
            np.savez_compressed(stream, info=np.array(json.dumps(info)), **model.arrays())
        os.replace(temporary, path)
