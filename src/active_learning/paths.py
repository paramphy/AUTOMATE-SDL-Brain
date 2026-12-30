from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any


def resolve_workspace_paths(project_root: Path, config: dict[str, Any]) -> dict[str, Path]:
    """Resolve the candidate CSV and experiment-specific output workspace."""
    root = project_root.resolve()
    configured_workspace = Path(str(config.get("workspace", "data"))).expanduser()
    base_workspace = (
        configured_workspace.resolve()
        if configured_workspace.is_absolute()
        else (root / configured_workspace).resolve()
    )

    selected = str(config.get("candidate_csv_path") or "").strip()
    if selected:
        candidate = Path(selected).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        candidate = candidate.resolve()
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", candidate.stem).strip("-._")[:40] or "experiment"
        suffix = hashlib.sha1(str(candidate).casefold().encode("utf-8")).hexdigest()[:8]
        workspace = (base_workspace / "runs" / f"{slug}-{suffix}").resolve()
    else:
        candidate = (base_workspace / "candidate_pool.csv").resolve()
        workspace = base_workspace

    workspace.mkdir(parents=True, exist_ok=True)
    return {
        "workspace": workspace,
        "candidate": candidate,
        "recommendations": workspace / "recommendations.csv",
        "status": workspace / "status.yaml",
        "control": workspace / "control.yaml",
        "worker_pid": workspace / ".active_learning.pid",
        "launcher_pid": workspace / ".dashboard_worker_launcher.pid",
        "worker_log": workspace / "logs" / "active_learning.log",
        "api_log": workspace / "logs" / "dashboard_api.log",
    }
