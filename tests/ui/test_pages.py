"""Streamlit AppTest smoke tests: every module loads without an exception, shows its
not-available state when its artefacts are missing, and shows real content when they
exist. No database is involved: the dashboard reads artefacts only."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from p2plus import artefacts
from p2plus.ingest import DQ_FILES, _write_dq_artefacts
from p2plus.profiling import code_values, column_profile
from p2plus.split import make_split, summarise
from p2plus.synthetic import generate_frame
from p2plus.ui.registry import MODULES
from p2plus.validation import coerce_types, validate

APP = Path(__file__).resolve().parents[2] / "app"
MODULE_FILES = sorted((APP / "modules").glob("*.py"))


def _html(at: AppTest) -> str:
    return " ".join(str(getattr(el, "proto", "")) for el in at.get("html"))


def _run(path: Path) -> AppTest:
    at = AppTest.from_file(str(path), default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


@pytest.fixture
def empty_artefacts(tmp_path, monkeypatch):
    monkeypatch.setenv("P2PLUS_ARTEFACTS_DIR", str(tmp_path / "artefacts"))
    return tmp_path / "artefacts"


@pytest.fixture
def phase1_artefacts(tmp_path, monkeypatch, spec):
    """Artefacts as ingest + split would write them, built from synthetic data."""
    base_dir = tmp_path / "artefacts"
    monkeypatch.setenv("P2PLUS_ARTEFACTS_DIR", str(base_dir))
    base = base_dir / spec.key
    frame = generate_frame(spec, 3000, seed=4)
    raw = frame.rename(columns={c.name: c.source for c in spec.columns}).astype(object)
    typed, findings = coerce_types(raw, spec)
    findings += validate(typed, spec)
    recon = pd.DataFrame({"item": ["rows"], "source": [3000.0], "database": [3000.0], "matches": [True]})
    _write_dq_artefacts(base, findings, typed, spec, recon)
    artefacts.update_manifest(base, "ingest", {"run_id": "test", "status": "succeeded", "source_kind": "synthetic",
                                               "source_file": "synthetic.csv", "source_sha256": "0" * 64,
                                               "spec_sha256": spec.sha256_of_spec, "rows": 3000,
                                               "loaded_rows": 3000})
    target = pd.Series(frame["default_next_month"].to_numpy(), index=frame["client_id"].to_numpy())
    from p2plus.settings import SplitSettings
    cfg = SplitSettings(42, 0.2, 0.1, 0.1, 5)
    assignment = make_split(frame["client_id"].to_numpy(), target.to_numpy(), cfg)
    summary, folds = summarise(assignment, target)
    artefacts.write_frame(base, "split/partition_summary.parquet", summary)
    artefacts.write_frame(base, "split/fold_summary.parquet", folds)
    artefacts.update_manifest(base, "split", {"split_id": "t", "sha256": "a" * 64, "seed": 42, "cv_folds": 5,
                                              "source_kind": "synthetic"})
    return base


def test_eight_modules_have_page_files():
    assert len(MODULES) == 8
    names = {p.stem for p in MODULE_FILES}
    for m in MODULES:
        assert f"{m.number:02d}_{m.slug}" in names


@pytest.mark.parametrize("path", MODULE_FILES, ids=lambda p: p.stem)
def test_every_page_has_an_empty_state(empty_artefacts, path):
    at = _run(path)
    html = _html(at)
    if path.stem != "00_home":
        assert "Not available yet" in html
        assert not at.metric, "no numbers may appear before their artefacts exist"


def test_main_entry_point_runs(empty_artefacts):
    _run(APP / "main.py")


def test_data_quality_with_artefacts(phase1_artefacts):
    at = _run(APP / "modules" / "01_data_quality.py")
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Rows loaded"] == "3,000"
    assert metrics["Blocking errors"] == "0"
    assert "Synthetic data." in _html(at)
    assert len(at.tabs) == 5
    assert at.dataframe, "findings table rendered"


def test_portfolio_shows_partitions_but_not_segments(phase1_artefacts):
    at = _run(APP / "modules" / "02_portfolio_overview.py")
    metrics = {m.label: m.value for m in at.metric}
    assert metrics == {"Train": "1,800", "Calibration": "300", "Threshold-validation": "300", "Test": "600"}
    assert "Not available yet: segment default rates" in _html(at)


def test_later_modules_stay_unavailable_after_phase1(phase1_artefacts):
    for path in MODULE_FILES[3:]:
        at = _run(path)
        assert "Not available yet" in _html(at) and not at.metric


def test_damaged_artefact_shows_error_not_traceback(phase1_artefacts):
    (phase1_artefacts / DQ_FILES["findings"]).write_bytes(b"not parquet")
    at = AppTest.from_file(str(APP / "modules" / "01_data_quality.py"), default_timeout=60).run()
    assert not at.exception
    assert at.error and "could not be displayed" in at.error[0].value
