from __future__ import annotations

from pathlib import Path

from active_learning.paths import resolve_workspace_paths


def test_default_paths_use_campaign_filenames(tmp_path: Path):
    paths = resolve_workspace_paths(tmp_path, {"workspace": "data"})

    assert paths["candidate"] == (tmp_path / "data" / "experimental_data.csv").resolve()
    assert paths["index"] == (tmp_path / "data" / "experiment_index.yaml").resolve()
    assert paths["workspace"] == (tmp_path / "data").resolve()


def test_campaign_source_uses_separate_brain_workspace(tmp_path: Path):
    campaign = tmp_path / "shared" / "campaign-run"
    campaign.mkdir(parents=True)
    config = {"workspace": "data", "campaign_path": str(campaign)}

    paths = resolve_workspace_paths(tmp_path, config)

    assert paths["campaign"] == campaign.resolve()
    assert paths["candidate"] == (campaign / "experimental_data.csv").resolve()
    assert paths["index"] == (campaign / "experiment_index.yaml").resolve()
    assert paths["workspace"].parent == (tmp_path / "data" / "runs").resolve()
    assert paths["workspace"].name.startswith("campaign-run-")
    assert campaign not in paths["workspace"].parents
    assert paths["recommendations"].parent == paths["workspace"]


def test_campaigns_with_same_name_get_separate_workspaces(tmp_path: Path):
    first = tmp_path / "one" / "campaign"
    second = tmp_path / "two" / "campaign"
    first.mkdir(parents=True)
    second.mkdir(parents=True)

    first_paths = resolve_workspace_paths(tmp_path, {"campaign_path": str(first)})
    second_paths = resolve_workspace_paths(tmp_path, {"campaign_path": str(second)})

    assert first_paths["workspace"] != second_paths["workspace"]
