"""Saved pipeline outputs ("artefacts").

The dashboard reads only these files; it never queries the database or retrains.
Each dataset has its own folder with a manifest.json that records which stages have
produced output, when, and from which data.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from cri.errors import ArtefactMissingError

MANIFEST = "manifest.json"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_frame(base: Path, relative: str, frame: pd.DataFrame) -> Path:
    path = base / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    frame.to_parquet(tmp, index=False)
    os.replace(tmp, path)
    return path


def read_frame(base: Path, relative: str) -> pd.DataFrame:
    path = base / relative
    if not path.is_file():
        raise ArtefactMissingError(str(relative))
    return pd.read_parquet(path)


def exists(base: Path, relative: str) -> bool:
    return (base / relative).is_file()


def read_manifest(base: Path) -> dict:
    path = base / MANIFEST
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def update_manifest(base: Path, stage: str, record: dict) -> dict:
    manifest = read_manifest(base)
    manifest.setdefault("stages", {})[stage] = {**record, "updated_at": utc_now()}
    _atomic_write_bytes(base / MANIFEST, json.dumps(manifest, indent=2, default=str).encode("utf-8"))
    return manifest


def remove_stage_outputs(base: Path, stage: str, relatives: list[str]) -> None:
    """Delete a stage's outputs and its manifest entry (used when upstream data changes)."""
    for rel in relatives:
        (base / rel).unlink(missing_ok=True)
    manifest = read_manifest(base)
    if stage in manifest.get("stages", {}):
        del manifest["stages"][stage]
        _atomic_write_bytes(base / MANIFEST, json.dumps(manifest, indent=2, default=str).encode("utf-8"))


# Pipeline stages. A stage's outputs live in the folders listed; rerunning a stage makes
# the stages that depend on it stale, so their outputs and manifest entries are removed.
STAGE_ORDER = ("ingest", "split", "features", "eda", "analysis", "models", "evaluation", "explain", "monitoring",
               "robustness")
_MODEL_CHAIN = ["models", "evaluation", "explain", "monitoring", "robustness"]
DEPENDENTS = {
    "ingest": list(STAGE_ORDER[1:]),
    "split": ["eda", "analysis", *_MODEL_CHAIN],
    "features": ["eda", "analysis", *_MODEL_CHAIN],
    "eda": [],
    "analysis": [],
    "models": ["evaluation", "explain", "monitoring", "robustness"],
    "evaluation": ["monitoring"],
    "explain": [],
    "monitoring": [],
    "robustness": [],
}
STAGE_DIRS = {"split": ["split"], "features": ["features"], "eda": ["eda"], "analysis": ["analysis"],
              "models": ["models"], "evaluation": ["evaluation"], "explain": ["explain"],
              "monitoring": ["monitoring"], "robustness": ["robustness"]}


def invalidate_after(base: Path, stage: str) -> None:
    import shutil

    later = DEPENDENTS[stage]
    manifest = read_manifest(base)
    stages = manifest.get("stages", {})
    for name in later:
        for folder in STAGE_DIRS.get(name, []):
            shutil.rmtree(base / folder, ignore_errors=True)
        stages.pop(name, None)
    if base.exists():
        _atomic_write_bytes(base / MANIFEST, json.dumps(manifest, indent=2, default=str).encode("utf-8"))
