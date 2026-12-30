from __future__ import annotations

import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

log_dir = ROOT / "data" / "logs"
log_dir.mkdir(parents=True, exist_ok=True)
log_stream = (log_dir / "dashboard_api.log").open("a", encoding="utf-8")
sys.stdout = log_stream
sys.stderr = log_stream
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
    handlers=[logging.StreamHandler(log_stream)],
    force=True,
)

import uvicorn  # noqa: E402


if __name__ == "__main__":
    uvicorn.run(
        "active_learning.dashboard_api:app",
        host="127.0.0.1",
        port=8765,
        reload=False,
        log_level="info",
    )
