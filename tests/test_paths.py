from __future__ import annotations

from pathlib import Path

from active_learning.paths import resolve_workspace_paths


def test_default_workspace_keeps_legacy_candidate_location(tmp_path: Path):
    paths = resolve_workspace_paths(tmp_path, {"workspace": "data"})

    assert paths["candidate"] == (tmp_path / "data" / "candidate_pool.csv").resolve()
    assert paths["workspace"] == (tmp_path / "data").resolve()


def test_selected_csv_uses_external_source_and_separate_output_workspace(tmp_path: Path):
    source = tmp_path / "experiments" / "CuS-ZnS.csv"
    source.parent.mkdir()
    source.write_text("candidate_id,x,y\nC1,1,2\n", encoding="utf-8")

    paths = resolve_workspace_paths(
        tmp_path,
        {"workspace": "data", "candidate_csv_path": str(source)},
    )

    assert paths["candidate"] == source.resolve()
    assert paths["workspace"].parent == (tmp_path / "data" / "runs").resolve()
    assert paths["workspace"].name.startswith("CuS-ZnS-")


def test_different_candidate_paths_do_not_share_output_workspace(tmp_path: Path):
    first = tmp_path / "first" / "candidate_pool.csv"
    second = tmp_path / "second" / "candidate_pool.csv"
    first.parent.mkdir()
    second.parent.mkdir()
    first.touch()
    second.touch()

    first_paths = resolve_workspace_paths(tmp_path, {"workspace": "data", "candidate_csv_path": str(first)})
    second_paths = resolve_workspace_paths(tmp_path, {"workspace": "data", "candidate_csv_path": str(second)})

    assert first_paths["workspace"] != second_paths["workspace"]
