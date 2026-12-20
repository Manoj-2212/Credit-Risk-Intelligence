"""Artefact access for the dashboard. The dashboard never touches the database."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import streamlit as st

from p2plus import artefacts
from p2plus.errors import P2PlusError
from p2plus.settings import Settings, load_settings
from p2plus.spec import DatasetSpec, load_spec


@dataclass(frozen=True)
class Context:
    settings: Settings
    spec: DatasetSpec
    base: Path
    manifest: dict

    def stage(self, key: str) -> dict | None:
        return self.manifest.get("stages", {}).get(key)

    def stage_ready(self, key: str) -> bool:
        rec = self.stage(key)
        return bool(rec) and rec.get("status", "succeeded") == "succeeded"

    @property
    def source_kind(self) -> str | None:
        rec = self.stage("ingest")
        return rec.get("source_kind") if rec else None


def load_context() -> Context:
    """Settings, specification and manifest. Raises P2PlusError with a readable message."""
    settings = load_settings()
    spec = load_spec(settings.dataset_spec_path())
    base = settings.dataset_artefacts(spec.key)
    return Context(settings, spec, base, artefacts.read_manifest(base))


@st.cache_data(show_spinner=False, max_entries=64)
def _read_parquet(path: str, mtime: float) -> pd.DataFrame:  # mtime is part of the cache key
    return pd.read_parquet(path)


def read_artefact(ctx: Context, relative: str) -> pd.DataFrame | None:
    """Return the artefact, or None when it does not exist (callers show an empty state)."""
    path = ctx.base / relative
    if not path.is_file():
        return None
    return _read_parquet(str(path), path.stat().st_mtime)


def context_or_stop() -> Context:
    try:
        return load_context()
    except P2PlusError as exc:
        st.error(f"**The application is not configured correctly.** {exc}", icon=":material/settings_alert:")
        st.stop()
        raise  # unreachable; keeps type checkers satisfied
