"""A pretend lab, to try maps mode without instruments. All results are SIMULATED.

    python tools/practice_lab.py practice        makes a campaign, then "measures" every selected film

Leave it running, point config.yaml at the folder, and start the worker in another terminal.
See docs/MAPS.md, "Practise first".
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from active_learning.maps import write_results_file  # noqa: E402

ENERGY = np.linspace(1.0, 3.0, 81)
NY, NX = 20, 25
STEPS = "synthesis.post_processing.setpoints.steps"


def true_phase(x: np.ndarray, temperature: float) -> np.ndarray:
    """Invented: four phases, one of them only at high temperature."""
    t = (temperature - 300) / 200
    phase = np.where(x < 0.48 + 0.10 * t, 1, 2)
    phase = np.where(t > 0.55 + 1.5 * (x - 0.50) ** 2, 3, phase)
    return np.where(x < 0.20 + 0.10 * t, 0, phase)


def spectra(phase: np.ndarray, x: np.ndarray) -> np.ndarray:
    gap = (np.array([1.95, 1.62, 1.45, 1.78])[phase] - 0.2 * (x - 0.5))[..., None]
    peak = np.array([1.12, 1.28, 1.08, 1.45])[phase][..., None]
    height = np.array([0.02, 0.10, 0.22, 0.16])[phase][..., None]
    return 3 * np.sqrt(np.clip(ENERGY - gap, 0, None)) / ENERGY + height * np.exp(-0.5 * ((ENERGY - peak) / 0.06) ** 2)


def measure(folder: Path, cu: float, temperature: float, rng: np.random.Generator) -> None:
    yy, xx = np.meshgrid(np.linspace(-1, 1, NY), np.linspace(-1, 1, NX), indexing="ij")
    composition = np.clip(cu + 0.08 * xx + 0.015 * yy, 0, 1)
    true = composition + rng.normal(0, 0.006)
    signal = np.mean([spectra(true_phase(true + s, temperature), true) for s in np.linspace(-0.012, 0.012, 7)], axis=0)
    signal = signal * rng.normal(1, 0.03) + rng.normal(0, 0.012, signal.shape)
    write_results_file(folder / "results.nc", composition, signal, ENERGY)


def create(folder: Path, count: int = 150, seed: int = 1) -> None:
    """The same two files that AUTOMATE-SDL writes for a campaign run."""
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    cu, temperature = rng.permutation(np.linspace(0.08, 0.92, count)), rng.permutation(np.linspace(300, 500, count))
    rows, candidates = [], []
    for i in range(count):
        name = f"practice_{i + 1:03d}"
        candidates.append({"index": i + 1, "experiment_id": f"EXP_{i + 1:04d}", "experiment_name": name,
                           "setup_path": f"experiments/{name}/experiment_setup.yaml"})
        rows.append({"candidate_index": i + 1, "experiment_id": f"EXP_{i + 1:04d}", "experiment_name": name,
                     "data_path": str((folder / name).resolve()), "materials.stoichiometry.Cu": cu[i],
                     "materials.stoichiometry.Zn": 1 - cu[i],
                     STEPS: json.dumps([{"temperature_C": temperature[i], "time_min": 20.0}])})
    pd.DataFrame(rows).to_csv(folder / "experimental_data.csv", index=False)
    index = {"schema_version": 1, "campaign_id": "PRACTICE", "source_campaign_id": "PRACTICE", "batch_size": 10,
             "total_candidates": count, "selected_indices": list(range(1, 11)), "converged": False, "candidates": candidates}
    (folder / "experiment_index.yaml").write_text(yaml.safe_dump(index, sort_keys=False), encoding="utf-8")


def measure_selected(folder: Path) -> list[int]:
    """Make and measure every selected film that has no results yet."""
    index = yaml.safe_load((folder / "experiment_index.yaml").read_text(encoding="utf-8"))
    frame = pd.read_csv(folder / "experimental_data.csv").set_index("candidate_index")
    done = []
    for i in index["selected_indices"]:
        row = frame.loc[i]
        if not (Path(row["data_path"]) / "results.nc").is_file():
            measure(Path(row["data_path"]), row["materials.stoichiometry.Cu"],
                    json.loads(row[STEPS])[0]["temperature_C"], np.random.default_rng(1000 + i))
            done.append(i)
    return done


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--seconds", type=float, default=5, help="how often to look for newly selected films")
    args = parser.parse_args()
    if not (args.folder / "experiment_index.yaml").is_file():
        create(args.folder)
        print("Made a practice campaign in", args.folder.resolve())
    print("Measuring selected films. Ctrl+C to stop.")
    try:
        while True:
            done = measure_selected(args.folder)
            if done:
                print("Measured films", done, flush=True)
            time.sleep(args.seconds)
    except KeyboardInterrupt:
        print("Practice lab stopped.")
