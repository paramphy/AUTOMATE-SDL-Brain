from __future__ import annotations

import argparse
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from .engine import ActiveLearningEngine, atomic_write_yaml, read_yaml
from .maps import maps_enabled


def load_config(config_path: Path) -> dict[str, Any]:
    if not config_path.is_file():
        raise FileNotFoundError(f"Config file not found: {config_path}")
    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    if not isinstance(config, dict):
        raise ValueError("config.yaml must contain a YAML mapping.")
    local_config_path = config_path.with_name("config.local.yaml")
    if local_config_path.is_file():
        local_config = yaml.safe_load(local_config_path.read_text(encoding="utf-8")) or {}
        if isinstance(local_config, dict) and local_config.get("campaign_path"):
            config["campaign_path"] = str(local_config["campaign_path"])
    return config


def make_engine(config_path: Path) -> ActiveLearningEngine:
    config = load_config(config_path)
    if maps_enabled(config):
        from .map_engine import MapEngine

        return MapEngine(config=config, project_root=config_path.parent)
    return ActiveLearningEngine(config=config, project_root=config_path.parent)


def write_command(engine: ActiveLearningEngine, command: str) -> None:
    atomic_write_yaml(
        engine.control_file,
        {"command": command, "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")},
    )
    print(f"Wrote {command} to {engine.control_file}")
    if command == "START":
        print("Start the worker with: python run.py")


def print_status(engine: ActiveLearningEngine) -> None:
    status = read_yaml(engine.status_file)
    if not status:
        print("No status file yet. Start the engine with: python run.py")
        print(f"Workspace: {engine.workspace}")
        return
    print(yaml.safe_dump(status, sort_keys=False, allow_unicode=True))


def configure_logging(engine: ActiveLearningEngine) -> None:
    engine.log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler(engine.log_file, encoding="utf-8"),
            logging.StreamHandler(),
        ],
        force=True,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Standalone CSV-driven Ax/BoTorch active-learning worker."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "config.yaml",
        help="Path to config.yaml (default: project config.yaml).",
    )
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument("--once", action="store_true", help="Run one cycle and exit.")
    commands.add_argument("--status", action="store_true", help="Print status.yaml and exit.")
    commands.add_argument("--pause", action="store_true", help="Pause a running worker.")
    commands.add_argument("--resume", action="store_true", help="Resume a paused worker.")
    commands.add_argument("--stop", action="store_true", help="Stop a running worker.")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    engine = make_engine(args.config.expanduser().resolve())

    if args.status:
        print_status(engine)
        return
    if args.pause:
        write_command(engine, "PAUSE")
        return
    if args.resume:
        write_command(engine, "RESUME")
        return
    if args.stop:
        write_command(engine, "STOP")
        return

    configure_logging(engine)
    logging.getLogger(__name__).info("Workspace: %s", engine.workspace)
    engine.run(once=args.once)


if __name__ == "__main__":
    main()
