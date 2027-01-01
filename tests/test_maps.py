from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import practice_lab  # noqa: E402
from active_learning.campaign import load_campaign_data  # noqa: E402
from active_learning.engine import ActiveLearningEngine  # noqa: E402
from active_learning.handoff import append_selected  # noqa: E402
from active_learning.map_engine import MODEL_FILENAME, MapEngine  # noqa: E402
from active_learning.maps import (  # noqa: E402
    InputScale, MapSettings, expand_json_columns, expected_composition, read_results_file, write_results_file,
)
from active_learning.phase_gp import PhaseGP  # noqa: E402

TEMPERATURE = "synthesis.post_processing.setpoints.steps[0].temperature_C"


def make_config(campaign: Path, handoff: bool = False) -> dict:
    return {
        "campaign_path": str(campaign), "minimum_observations_per_metric": 8, "batch_size": 5,
        "poll_interval_seconds": 2, "handoff": {"enabled": handoff},
        "maps": {
            "enabled": True,
            "composition": {"name": "Cu_fraction", "column": "materials.stoichiometry.Cu", "half_width": 0.08,
                            "ratio_to": ["materials.stoichiometry.Cu", "materials.stoichiometry.Zn"]},
            "settings": [{"name": "temperature_C", "column": TEMPERATURE}],
        },
    }


@pytest.fixture
def campaign(tmp_path):
    folder = tmp_path / "run"
    practice_lab.create(folder, count=60)
    return folder


def index_of(campaign: Path) -> dict:
    return yaml.safe_load((campaign / "experiment_index.yaml").read_text(encoding="utf-8"))


def test_settings_inside_lists_become_columns():
    frame = pd.DataFrame({"steps": [json.dumps([{"temperature_C": t, "flow": True, "gas": {"H2S": 5}}]) for t in (400, 450)],
                          "elements": ['["Cu","Zn"]'] * 2, "name": ["a", "b"]})
    out = expand_json_columns(frame)
    assert out["steps[0].temperature_C"].tolist() == [400, 450]
    assert out["steps[0].gas.H2S"].tolist() == [5, 5]
    assert len(out.columns) == 5


def test_table_mode_now_sees_the_processing_temperature(campaign):
    _, _, parameters = load_campaign_data(campaign, {"outcome_columns": ["bandgap_eV"]})
    assert TEMPERATURE in parameters


def test_results_file_round_trip_drops_bad_points(tmp_path):
    composition, energy = np.full((6, 8), 0.4), np.linspace(1, 3, 20)
    spectra = np.ones((6, 8, 20)); spectra[0, 0, 3] = np.nan
    path = write_results_file(tmp_path / "film" / "results.nc", composition, spectra, energy, bandgap_eV=composition)
    assert read_results_file(path)["spectra"].shape == (47, 20)
    assert [p.name for p in path.parent.iterdir()] == ["results.nc"]


def test_damaged_file_is_reported_and_recovers(campaign):
    practice_lab.measure_selected(campaign)
    broken = campaign / "practice_001" / "results.nc"
    good = broken.read_bytes(); broken.write_bytes(good[:500])
    frame, _, _ = load_campaign_data(campaign, make_config(campaign))
    assert frame["phase_map"].notna().sum() == 9
    assert "practice_001/results.nc cannot be read" in frame.loc[0, "map_problem"]
    broken.write_bytes(good)
    frame, _, _ = load_campaign_data(campaign, make_config(campaign))
    assert frame["phase_map"].notna().sum() == 10


def test_unknown_column_names_the_choices(campaign):
    config = make_config(campaign); config["maps"]["settings"][0]["column"] = "nope"
    with pytest.raises(ValueError, match="nope.*temperature_C"):
        load_campaign_data(campaign, config)


def test_own_composition_model_is_used(campaign, tmp_path, monkeypatch):
    (tmp_path / "my_model.py").write_text("import numpy as np\ndef predict(film): return np.full((2, 3), film['Cu_fraction'])\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    config = make_config(campaign); config["maps"]["composition"]["plugin"] = "my_model:predict"
    frame, _, _ = load_campaign_data(campaign, config)
    assert np.allclose(expected_composition(MapSettings.from_config(config), frame.iloc[3]), frame["Cu_fraction"].iloc[3])


def test_hand_off_only_appends(campaign):
    before = index_of(campaign)
    assert append_selected(campaign, [12, 3, 12, 20]) == [12, 20]
    after = index_of(campaign)
    assert after["selected_indices"] == before["selected_indices"] + [12, 20]
    assert {k: v for k, v in after.items() if k != "selected_indices"} == {k: v for k, v in before.items() if k != "selected_indices"}
    with pytest.raises(ValueError, match="outside"):
        append_selected(campaign, [61])


def test_recommends_but_does_not_touch_the_campaign_by_default(campaign, tmp_path):
    practice_lab.measure_selected(campaign)
    before = (campaign / "experiment_index.yaml").read_bytes(), (campaign / "experimental_data.csv").read_bytes()
    engine = MapEngine(make_config(campaign), tmp_path)
    engine.run(once=True)
    picked = pd.read_csv(engine.recommendation_file)["candidate_index"]
    assert len(set(picked)) == 5 and picked.min() > 10
    assert before == ((campaign / "experiment_index.yaml").read_bytes(), (campaign / "experimental_data.csv").read_bytes())


def test_closed_loop_learns_the_hidden_phases(campaign, tmp_path):
    engine = MapEngine(make_config(campaign, handoff=True), tmp_path)
    for _ in range(9):
        practice_lab.measure_selected(campaign)
        engine.run(once=True)
        if len(index_of(campaign)["selected_indices"]) >= 30:
            break
    chosen = index_of(campaign)["selected_indices"]
    assert len(chosen) == len(set(chosen)) >= 30 and chosen[:10] == list(range(1, 11))
    status = yaml.safe_load(engine.status_file.read_text(encoding="utf-8"))
    assert status["last_error"] is None and status["iteration"] >= 4

    data = np.load(engine.workspace / MODEL_FILENAME, allow_pickle=False)
    model, info = PhaseGP.from_arrays(data), json.loads(str(data["info"]))
    x, t = np.meshgrid(np.linspace(0.05, 0.95, 40), np.linspace(300, 500, 40))
    units = np.column_stack([(v.ravel() - lo) / (hi - lo) for v, lo, hi in zip((x, t), info["low"], info["high"])])
    group = model.probability(units).argmax(1)
    truth = np.array([practice_lab.true_phase(a, b) for a, b in zip(x.ravel(), t.ravel())])
    agree = sum(np.bincount(truth[group == k]).max() for k in set(group)) / len(truth)
    assert agree > 0.88


def test_worker_retries_after_an_error(campaign, tmp_path, monkeypatch):
    engine = MapEngine(make_config(campaign), tmp_path)
    good = (campaign / "experimental_data.csv").read_bytes()
    (campaign / "experimental_data.csv").write_bytes(b"")
    states = []

    def fake_sleep(_seconds):
        states.append(yaml.safe_load(engine.status_file.read_text(encoding="utf-8"))["state"])
        (campaign / "experimental_data.csv").write_bytes(good)
        if len(states) == 2:
            engine.control_file.write_text("command: STOP\n", encoding="utf-8")

    monkeypatch.setattr("active_learning.engine.time.sleep", fake_sleep)
    engine.run()
    assert states == ["ERROR", "RUNNING"]


def test_scale_leaves_out_constant_settings(campaign):
    config = make_config(campaign)
    frame, _, _ = load_campaign_data(campaign, config)
    frame["temperature_C"] = 400.0
    assert InputScale(MapSettings.from_config(config), frame).names == ["Cu_fraction"]


def test_table_engine_is_unchanged_when_maps_are_off(campaign, tmp_path):
    engine = ActiveLearningEngine({"campaign_path": str(campaign), "outcome_columns": ["bandgap_eV"]}, tmp_path)
    assert engine.outcome_columns == ["bandgap_eV"] and engine.handoff is False


def test_dashboard_shows_named_inputs_and_measured_films(campaign, tmp_path, monkeypatch):
    from active_learning import dashboard_api as api

    practice_lab.measure_selected(campaign)
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(make_config(campaign)), encoding="utf-8")
    monkeypatch.setattr(api, "ROOT", tmp_path)
    monkeypatch.setattr(api, "CONFIG_FILE", tmp_path / "config.yaml")
    monkeypatch.setattr(api, "LOCAL_CONFIG_FILE", tmp_path / "config.local.yaml")
    config = api.load_config()
    payload = api.make_dashboard_payload(config, api.workspace_paths(config))
    assert payload["campaign_error"] == ""
    assert payload["config"]["parameter_columns"] == ["Cu_fraction", "temperature_C"]
    json.dumps(payload)
    assert "10" in str(payload["counts"]["completed"])
