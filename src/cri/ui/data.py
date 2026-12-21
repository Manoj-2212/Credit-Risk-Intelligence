"""What a page needs to know: the selected dataset, the mode, and the saved outputs.

The analysis pages read artefacts only. The Datasets page is the one place that writes
(an upload is loaded into PostgreSQL through the same pipeline functions the command
line uses).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import streamlit as st

from cri import artefacts
from cri.datasets import Dataset, list_datasets, load_dataset
from cri.errors import CRIError
from cri.settings import Settings, load_settings

MODE_KEY, DATASET_KEY = "cri_mode", "cri_dataset"


@dataclass(frozen=True)
class Context:
    settings: Settings
    ds: Dataset
    base: Path
    manifest: dict
    analyst: bool

    @property
    def spec(self):
        return self.ds.spec

    def stage(self, key: str) -> dict | None:
        return self.manifest.get("stages", {}).get(key)

    def stage_ready(self, key: str) -> bool:
        rec = self.stage(key)
        return bool(rec) and rec.get("status", "succeeded") == "succeeded"

    @property
    def source_kind(self) -> str | None:
        rec = self.stage("ingest")
        return rec.get("source_kind") if rec else None

    def t(self, business: str, analyst: str) -> str:
        """Business wording by default, technical wording in Analyst Mode."""
        return analyst if self.analyst else business


def current_mode() -> str:
    if MODE_KEY not in st.session_state:
        st.session_state[MODE_KEY] = "Analyst" if st.query_params.get("mode") == "analyst" else "Business"
    return st.session_state[MODE_KEY]


def is_analyst() -> bool:
    return current_mode() == "Analyst"


def current_dataset(settings: Settings) -> str:
    known = [d["key"] for d in list_datasets(settings)]
    if DATASET_KEY not in st.session_state:
        wanted = st.query_params.get("ds")
        st.session_state[DATASET_KEY] = wanted if wanted in known else settings.active_dataset
    if st.session_state[DATASET_KEY] not in known:
        st.session_state[DATASET_KEY] = settings.active_dataset
    return st.session_state[DATASET_KEY]


def load_context() -> Context:
    settings = load_settings()
    ds = load_dataset(settings, current_dataset(settings))
    base = settings.dataset_artefacts(ds.key)
    return Context(settings, ds, base, artefacts.read_manifest(base), is_analyst())


@st.cache_data(show_spinner=False, max_entries=128)
def _read_parquet(path: str, mtime: float) -> pd.DataFrame:  # mtime is part of the cache key
    return pd.read_parquet(path)


def read_artefact(ctx: Context, relative: str) -> pd.DataFrame | None:
    """Return the artefact, or None when it does not exist (callers show an empty state)."""
    path = ctx.base / relative
    if not path.is_file():
        return None
    try:
        return _read_parquet(str(path), path.stat().st_mtime)
    except Exception as exc:  # damaged file: a clear message and stop, never a traceback
        from cri.ui.components import error_state
        error_state(f"Saved result {relative}", exc)
        st.stop()
        raise


def read_json(ctx: Context, relative: str) -> dict | None:
    import json

    path = ctx.base / relative
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def context_or_stop() -> Context:
    try:
        return load_context()
    except CRIError as exc:
        st.error(f"**The application is not configured correctly.** {exc}", icon=":material/settings_alert:")
        st.stop()
        raise  # unreachable; keeps type checkers satisfied
