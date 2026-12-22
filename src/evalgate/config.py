"""Paths, config loading and hashing."""

import hashlib
import os
from pathlib import Path
from typing import Any

import yaml

from evalgate.schema import Scenario

ROOT = Path(os.environ.get("EVALGATE_ROOT", Path(__file__).resolve().parents[2]))
CONFIG = ROOT / "config"
SCENARIOS = ROOT / "data" / "scenarios"
KB = ROOT / "data" / "kb"
RUNS = ROOT / "runs"
CALIBRATION = ROOT / "calibration"

# The evaluation libraries report usage by default. Turn that off before they are imported.
TELEMETRY_OFF = {
    "DEEPEVAL_TELEMETRY_OPT_OUT": "1",
    "DEEPEVAL_DISABLE_DOTENV": "1",
    "RAGAS_DO_NOT_TRACK": "true",
    "ANONYMIZED_TELEMETRY": "False",
    "PHOENIX_TELEMETRY_ENABLED": "false",
    "LANGSMITH_TRACING": "false",  # our own OpenTelemetry spans are the only trace source
}


def disable_telemetry() -> None:
    os.environ.update(TELEMETRY_OFF)


def load_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text())


def load_scenarios(folder: Path = SCENARIOS) -> list[Scenario]:
    """Load every scenario file. The group comes from the file, so it cannot disagree."""
    scenarios = []
    for path in sorted(folder.glob("*.yaml")):
        data = load_yaml(path)
        scenarios += [Scenario(group=data["group"], **item) for item in data["scenarios"]]
    ids = [s.id for s in scenarios]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate scenario IDs")
    return scenarios


def hash_files(*folders: Path) -> str:
    """One hash over file names and contents, so any change to the inputs shows up."""
    digest = hashlib.sha256()
    for folder in folders:
        paths = sorted(p for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else [folder]
        for path in paths:
            if path.name.startswith("."):
                continue
            digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()[:16]


def run_dir(run: str) -> Path:
    """Accept a run ID or a path to a run folder."""
    path = Path(run)
    path = path if path.is_dir() else RUNS / run
    if not path.is_dir():
        raise FileNotFoundError(f"no run found at {path}")
    return path
