"""Optional hand-off: tell AUTOMATE-SDL which experiments to run next.

AUTOMATE-SDL starts any candidate listed in experiment_index.yaml under selected_indices. The list is
append-only. This is off by default, because it makes real films start without a person choosing them.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import yaml

from .campaign import INDEX_FILENAME, read_campaign_index


def append_selected(campaign: Path, candidate_indices: list[int]) -> list[int]:
    """Append the indices that are not listed yet, keeping everything else. Returns those added.

    `converged` is never set here: ending a campaign stays a person's decision.
    """
    document = read_campaign_index(campaign)  # also validates the file
    if document.get("converged"):
        return []
    selected = list(document["selected_indices"])
    new = [int(i) for i in dict.fromkeys(candidate_indices) if int(i) not in selected]
    outside = [i for i in new if not 1 <= i <= int(document["total_candidates"])]
    if outside:
        raise ValueError(f"Candidate indices outside the campaign: {outside}")
    if not new:
        return []
    document["selected_indices"] = selected + new
    path = campaign / INDEX_FILENAME
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="") as stream:
            yaml.safe_dump(document, stream, sort_keys=False, allow_unicode=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return new
