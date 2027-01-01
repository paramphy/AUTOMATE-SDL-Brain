"""Experiment maps: one results file per film, holding many measured points.

A film made with a composition gradient is one experiment but hundreds of points. This module
reads the settings block `maps` from config.yaml, reads and writes the results file, and turns
films into training rows. See docs/MAPS.md.
"""
from __future__ import annotations

import importlib
import json
import logging
import os
import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PureWindowsPath
from typing import Any

import numpy as np
import pandas as pd

LOGGER = logging.getLogger(__name__)

MAP_OUTCOME = "phase_map"  # 1.0 in memory when a film has a usable results file
PROBLEM_COLUMN = "map_problem"
MAX_POINTS_PER_FILM = 500


def maps_enabled(config: dict[str, Any]) -> bool:
    return bool((config.get("maps") or {}).get("enabled", False))


def apply_maps_mode(config: dict[str, Any]) -> dict[str, Any]:
    """In maps mode, the inputs and the outcome come from the `maps` block, not from CSV columns."""
    if not maps_enabled(config):
        return config
    settings = MapSettings.from_config(config)
    return {**config, "parameter_columns": settings.names, "outcome_columns": [MAP_OUTCOME]}


# ----------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class Setting:
    name: str
    column: str
    log: bool = False


@dataclass(frozen=True)
class MapSettings:
    results_file: str
    composition_name: str
    composition_column: str
    ratio_to: tuple[str, ...]
    half_width: float
    composition_plugin: str
    settings: tuple[Setting, ...]
    points_per_film: float
    groups: int | None

    @property
    def names(self) -> list[str]:
        return [self.composition_name, *(item.name for item in self.settings)]

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> "MapSettings":
        block = config.get("maps") or {}
        composition = block.get("composition") or {}
        if not composition.get("name") or not composition.get("column"):
            raise ValueError("maps.composition needs a name and a column.")
        items = []
        for item in block.get("settings") or []:
            scale = str(item.get("scale", "linear")).lower()
            if not item.get("name") or not item.get("column") or scale not in {"linear", "log"}:
                raise ValueError("Each maps.settings entry needs name, column, and scale linear or log.")
            items.append(Setting(str(item["name"]), str(item["column"]), scale == "log"))
        half_width = float(composition.get("half_width", 0.0))
        points = float(block.get("points_per_film", 25))
        groups = block.get("groups")
        if half_width < 0 or points <= 0 or (groups is not None and int(groups) < 2):
            raise ValueError("maps: half_width must be >= 0, points_per_film > 0, and groups empty or >= 2.")
        result = cls(
            results_file=str(block.get("results_file", "results.nc")),
            composition_name=str(composition["name"]),
            composition_column=str(composition["column"]),
            ratio_to=tuple(str(name) for name in composition.get("ratio_to") or []),
            half_width=half_width,
            composition_plugin=str(composition.get("plugin") or ""),
            settings=tuple(items),
            points_per_film=points,
            groups=int(groups) if groups is not None else None,
        )
        if len(set(result.names)) != len(result.names):
            raise ValueError("maps: composition and settings names must be different.")
        return result


# ----------------------------------------------------------------------
# Campaign CSV
# ----------------------------------------------------------------------
def expand_json_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Make numbers inside JSON-list cells visible as columns.

    AUTOMATE-SDL writes lists as JSON text, so `...setpoints.steps` hides the processing temperature.
    This adds, in memory, columns such as `...setpoints.steps[0].temperature_C`.
    """
    def leaves(value: Any, prefix: str) -> dict[str, float]:
        if isinstance(value, bool) or value is None or isinstance(value, str):
            return {}
        if isinstance(value, (int, float)):
            return {prefix: float(value)}
        pairs = value.items() if isinstance(value, dict) else enumerate(value)
        out: dict[str, float] = {}
        for key, child in pairs:
            out.update(leaves(child, f"{prefix}.{key}" if isinstance(value, dict) else f"{prefix}[{key}]"))
        return out

    added = []
    for column in frame.columns:
        text = frame[column].dropna()
        if text.empty or not text.map(lambda v: isinstance(v, str) and v.lstrip().startswith("[")).all():
            continue
        try:
            rows = [leaves(json.loads(v), str(column)) if isinstance(v, str) else {} for v in frame[column]]
        except ValueError:
            continue
        extra = pd.DataFrame(rows, index=frame.index)
        extra = extra[[name for name in extra.columns if name not in frame.columns and extra[name].notna().all()]]
        if not extra.empty:
            added.append(extra)
    return pd.concat([frame, *added], axis=1) if added else frame


def add_map_columns(frame: pd.DataFrame, campaign: Path, config: dict[str, Any]) -> pd.DataFrame:
    """Add named inputs, and mark which films have a usable results file. Nothing is written to disk."""
    settings = MapSettings.from_config(config)
    needed = [settings.composition_column, *settings.ratio_to, *(item.column for item in settings.settings)]
    missing = sorted(set(needed) - set(frame.columns))
    if missing:
        raise ValueError(
            "maps: these columns are not in experimental_data.csv: " + ", ".join(missing)
            + ". Available numeric columns: "
            + ", ".join(str(c) for c in frame.columns if pd.api.types.is_numeric_dtype(frame[c]))
        )
    clash = sorted(name for name in settings.names if name in frame.columns and name not in needed)
    if clash:
        raise ValueError("maps: choose other names, these are already CSV columns: " + ", ".join(clash))

    def numbers(column: str) -> pd.Series:
        values = pd.to_numeric(frame[column], errors="coerce")
        if not np.isfinite(values.to_numpy(dtype=float)).all():
            raise ValueError(f"maps: column '{column}' must hold a number in every row.")
        return values.astype(float)

    composition = numbers(settings.composition_column)
    if settings.ratio_to:
        total = sum(numbers(column) for column in settings.ratio_to)
        if (total <= 0).any():
            raise ValueError("maps: the ratio_to columns must add up to more than 0 in every row.")
        composition = composition / total
    new = {settings.composition_name: composition}
    for item in settings.settings:
        new[item.name] = numbers(item.column)
        if item.log and (new[item.name] <= 0).any():
            raise ValueError(f"maps: '{item.name}' has a log scale but contains values at or below 0.")

    ready, problems = [], []
    for value in frame["data_path"]:
        path = results_path(campaign, value, settings.results_file)
        problem = check_results_file(path) if path is not None else None
        ready.append(1.0 if path is not None and problem is None else np.nan)
        problems.append(problem or "")
    new[MAP_OUTCOME], new[PROBLEM_COLUMN] = ready, problems
    keep = frame.drop(columns=[name for name in new if name in frame.columns])
    return pd.concat([keep, pd.DataFrame(new, index=frame.index)], axis=1)


def results_path(campaign: Path, data_path: Any, filename: str) -> Path | None:
    """The film's results file, or None while it does not exist.

    data_path is written by AUTOMATE-SDL. If Brain runs on another computer, the same folder is
    looked for inside the selected campaign directory.
    """
    text = "" if data_path is None or data_path != data_path else str(data_path).strip()
    if not text:
        return None
    given = Path(text)
    folder = PureWindowsPath(text).name if "\\" in text else given.name
    for option in (given if given.is_absolute() else campaign / given, campaign / folder):
        if (option / filename).is_file():
            return option / filename
    return None


# ----------------------------------------------------------------------
# Results file
# ----------------------------------------------------------------------
def write_results_file(
    path: Path,
    composition: np.ndarray,
    absorbance: np.ndarray,
    energy_eV: np.ndarray,
    **other_maps: np.ndarray,
) -> Path:
    """For the analysis step: save one film's results. composition is (y, x), absorbance (y, x, energy).

    Any other (y, x) map can be added by name, e.g. bandgap_eV=..., log10_conductivity=...
    The file appears under its final name only when it is complete.
    """
    import xarray as xr

    path = Path(path)
    data = {"composition": (("y", "x"), np.asarray(composition, float)),
            "absorbance": (("y", "x", "energy_eV"), np.asarray(absorbance, "float32"))}
    data.update({name: (("y", "x"), np.asarray(value)) for name, value in other_maps.items()})
    dataset = xr.Dataset(data, coords={"energy_eV": np.asarray(energy_eV, float)},
                         attrs={"schema_version": 1})
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        dataset.to_netcdf(temporary, engine="h5netcdf")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


def read_results_file(path: Path) -> dict[str, np.ndarray]:
    """Composition and spectra of the usable points of one film. Raises ValueError when unusable."""
    import xarray as xr

    try:
        with xr.open_dataset(path) as dataset:
            for name, dims in (("composition", {"y", "x"}), ("absorbance", {"y", "x", "energy_eV"})):
                if name not in dataset or set(dataset[name].dims) != dims:
                    raise ValueError(f"needs a '{name}' layer with dimensions {sorted(dims)}")
            composition = dataset["composition"].transpose("y", "x").values.astype(float).ravel()
            absorbance = dataset["absorbance"].transpose("y", "x", "energy_eV").values.astype(float)
            energy = dataset["energy_eV"].values.astype(float)
    except ValueError as error:
        raise ValueError(str(error)) from error
    except Exception as error:  # a half-copied or damaged file can fail in many ways
        raise ValueError(f"cannot be read ({type(error).__name__})") from error
    spectra = absorbance.reshape(len(composition), -1)
    usable = np.isfinite(composition) & np.isfinite(spectra).all(axis=1) & (np.linalg.norm(spectra, axis=1) > 0)
    if usable.sum() < 25:
        raise ValueError(f"has only {int(usable.sum())} usable points; at least 25 are needed")
    positions = np.flatnonzero(usable)
    if len(positions) > MAX_POINTS_PER_FILM:  # neighbouring pixels add little, and all of them would be slow
        positions = np.sort(np.random.default_rng(0).choice(positions, MAX_POINTS_PER_FILM, replace=False))
    return {"composition": composition[positions], "spectra": spectra[positions], "energy_eV": energy}


@lru_cache(maxsize=4096)
def _cached_results(path: str, modified: int, size: int) -> dict[str, np.ndarray] | str:
    try:
        return read_results_file(Path(path))
    except ValueError as error:
        return str(error)


def load_results(path: Path) -> dict[str, np.ndarray] | str:
    """The film's points, or a sentence saying what is wrong. Re-read only when the file changes."""
    try:
        info = path.stat()
    except OSError as error:
        return f"cannot be read ({type(error).__name__})"
    return _cached_results(str(path), info.st_mtime_ns, info.st_size)


def check_results_file(path: Path) -> str | None:
    result = load_results(path)
    return f"{path.parent.name}/{path.name} {result}" if isinstance(result, str) else None


# ----------------------------------------------------------------------
# From films to model inputs
# ----------------------------------------------------------------------
class InputScale:
    """Turns named inputs into 0..1 numbers. Inputs that never vary in the candidate pool are left out."""

    def __init__(self, settings: MapSettings, pool: pd.DataFrame):
        self.names, self.low, self.high, self.log = [], [], [], []
        first = pool[settings.composition_name]
        ranges = [(settings.composition_name, max(0.0, float(first.min()) - settings.half_width),
                   float(first.max()) + settings.half_width, False)]
        ranges += [(s.name, float(pool[s.name].min()), float(pool[s.name].max()), s.log) for s in settings.settings]
        for name, low, high, log in ranges:
            if high > low:
                self.names.append(name); self.low.append(low); self.high.append(high); self.log.append(log)
        if settings.composition_name not in self.names:
            raise ValueError("maps: composition must vary, between films or through composition.half_width.")

    def unit(self, name: str, values: Any) -> np.ndarray:
        i = self.names.index(name)
        values, low, high = np.asarray(values, float), self.low[i], self.high[i]
        if self.log[i]:
            return np.log(values / low) / np.log(high / low)
        return (values - low) / (high - low)

    def rows(self, film: pd.Series, composition: np.ndarray) -> np.ndarray:
        """One row per point: its own composition, and the film's settings."""
        composition = np.asarray(composition, float).ravel()
        columns = [self.unit(self.names[0], composition)]
        columns += [np.full(composition.size, float(self.unit(name, film[name]))) for name in self.names[1:]]
        return np.column_stack(columns)


def expected_composition(settings: MapSettings, film: pd.Series) -> np.ndarray:
    """Composition map of a film that has not been made yet.

    With `composition.plugin: module:function`, your own model is called with the film's CSV row as a
    dictionary. Without it, a straight gradient of +- half_width around the requested value is used.
    """
    if settings.composition_plugin:
        module, _, function = settings.composition_plugin.partition(":")
        if not function:
            raise ValueError("maps.composition.plugin must look like module:function.")
        result = np.asarray(getattr(importlib.import_module(module), function)(film.to_dict()), float).ravel()
        result = result[np.isfinite(result)]
        if not result.size:
            raise ValueError("maps.composition.plugin returned no usable composition values.")
        return result
    centre = float(film[settings.composition_name])
    return np.clip(np.linspace(centre - settings.half_width, centre + settings.half_width, 25), 0.0, None)


def group_spectra(
    films: list[dict[str, np.ndarray]], groups: int | None = None, tolerance: float = 0.05, seed: int = 0
) -> tuple[list[np.ndarray], int, dict[int, float]]:
    """PCA and k-means on all films together, so a group number means the same on every film.

    The number of groups is the largest whose silhouette score is within `tolerance` of the best: one
    group too many can be joined later, but two phases merged into one stay hidden.
    """
    from sklearn.cluster import KMeans
    from sklearn.decomposition import PCA
    from sklearn.metrics import silhouette_score

    energy = films[0]["energy_eV"]
    for film in films:
        if len(film["energy_eV"]) != len(energy) or not np.allclose(film["energy_eV"], energy, rtol=1e-3):
            raise ValueError("maps: all results files must use the same energy_eV axis.")
    spectra = np.concatenate([film["spectra"] for film in films])
    spectra = spectra / np.linalg.norm(spectra, axis=1, keepdims=True)  # shape only: removes thickness
    scores_pca = PCA(min(4, spectra.shape[1]), random_state=seed).fit_transform(spectra)
    silhouettes: dict[int, float] = {}
    if groups is None:
        some = np.random.default_rng(seed).choice(len(scores_pca), min(2500, len(scores_pca)), replace=False)
        for k in range(2, 9):
            labels = KMeans(k, n_init=4, random_state=seed).fit_predict(scores_pca[some])
            silhouettes[k] = float(silhouette_score(scores_pca[some], labels))
        best = max(silhouettes.values())
        groups = max(k for k, value in silhouettes.items() if value >= best - tolerance)
    labels = KMeans(groups, n_init=10, random_state=seed).fit_predict(scores_pca)
    # Number the groups by composition, so that numbers stay similar from one update to the next.
    composition = np.concatenate([film["composition"] for film in films])
    order = np.argsort([composition[labels == k].mean() for k in range(groups)])
    labels = np.argsort(order)[labels]
    return np.split(labels, np.cumsum([len(f["composition"]) for f in films])[:-1]), groups, silhouettes
