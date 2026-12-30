from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from .campaign import DATA_FILENAME, INDEX_FILENAME


def resolve_workspace_paths(project_root: Path, config: dict[str, Any]) -> dict[str, Path | None]:
    """Resolve a read-only campaign source and a separate Brain output workspace."""
    root = project_root.resolve()
    configured_workspace = Path(str(config.get("workspace", "data"))).expanduser()
    base_workspace = (
        configured_workspace.resolve()
        if configured_workspace.is_absolute()
        else (root / configured_workspace).resolve()
    )

    selected = str(config.get("campaign_path") or "").strip()
    if selected:
        campaign = Path(selected).expanduser()
        if not campaign.is_absolute():
            campaign = root / campaign
        campaign = campaign.resolve()
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", campaign.name).strip("-._")[:40] or "campaign"
        suffix = hashlib.sha1(str(campaign).casefold().encode("utf-8")).hexdigest()[:8]
        workspace = (base_workspace / "runs" / f"{slug}-{suffix}").resolve()
        candidate = campaign / DATA_FILENAME
        index = campaign / INDEX_FILENAME
    else:
        campaign = None
        workspace = base_workspace
        candidate = base_workspace / DATA_FILENAME
        index = base_workspace / INDEX_FILENAME

    # All Brain-owned state stays outside the selected campaign directory.
    workspace.mkdir(parents=True, exist_ok=True)
    return {
        "campaign": campaign,
        "workspace": workspace,
        "candidate": candidate,
        "index": index,
        "recommendations": workspace / "recommendations.csv",
        "status": workspace / "status.yaml",
        "control": workspace / "control.yaml",
        "worker_pid": workspace / ".active_learning.pid",
        "launcher_pid": workspace / ".dashboard_worker_launcher.pid",
        "worker_log": workspace / "logs" / "active_learning.log",
        "api_log": workspace / "logs" / "dashboard_api.log",
    }
