"""Streamlit AppTest smoke tests: every module loads without an exception, shows its
not-available state when its artefacts are missing, and shows real content when they
exist. No database is involved: the dashboard reads artefacts only."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from cri import artefacts
from cri.ingest import DQ_FILES, _write_dq_artefacts
from cri.profiling import code_values, column_profile
from cri.split import make_split, summarise
from cri.synthetic import generate_frame
from cri.ui.registry import MODULES
from cri.validation import coerce_types, validate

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
    monkeypatch.setenv("CRI_ARTEFACTS_DIR", str(tmp_path / "artefacts"))
    return tmp_path / "artefacts"


@pytest.fixture
def phase1_artefacts(tmp_path, monkeypatch, spec):
    """Artefacts as ingest + split would write them, built from synthetic data."""
    base_dir = tmp_path / "artefacts"
    monkeypatch.setenv("CRI_ARTEFACTS_DIR", str(base_dir))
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
    from cri.settings import SplitSettings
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


def _kpis(at: AppTest) -> dict[str, str]:
    """KPI strip cells as {label: value}, read from the rendered HTML."""
    import re
    html = _html(at).replace("\\\"", '"')
    cells = re.findall(r'class=\\?"l\\?">([^<]+)</div><div class=\\?"v\\?">(?:<span[^>]*></span>)?([^<]+)<', html)
    return {label: value for label, value in cells}


def test_data_quality_with_artefacts(phase1_artefacts):
    at = _run(APP / "modules" / "01_data_quality.py")
    kpis = _kpis(at)
    assert kpis["Rows loaded"] == "3,000"
    assert kpis["Blocking errors"] == "0"
    html = _html(at)
    assert "Synthetic data." in html
    assert len(at.tabs) == 5
    assert "Decision log" in html and "cri-table" in html, "findings table rendered"
    assert "Treatment in the feature views" in html


def test_portfolio_shows_partitions_but_not_segments(phase1_artefacts):
    at = _run(APP / "modules" / "02_portfolio_overview.py")
    html = _html(at)
    assert "Not available yet: segment default rates" in html
    for label, rows in (("Train", "1,800"), ("Calibration", "300"), ("Threshold-validation", "300"),
                        ("Test", "600")):
        assert f">{label}</td>" in html and f">{rows}</td>" in html
    assert not _kpis(at), "no Train KPIs before the segment analysis exists"
    assert not at.metric


@pytest.fixture
def phase2_artefacts(phase1_artefacts, spec):
    """Adds the feature and Train-only EDA artefacts, computed by the real EDA functions
    on a synthetic feature frame (the dashboard never sees the database)."""
    from cri.eda import portfolio_kpis, segment_rates
    rng = np.random.default_rng(7)
    n = 1800
    frame = pd.DataFrame({
        "credit_limit": rng.choice([10_000, 50_000, 120_000, 200_000, 500_000], n).astype(float),
        "status_latest_group": rng.choice(["no_consumption", "paid_duly", "revolving", "delay_1", "delay_2",
                                           "delay_3plus"], n, p=[.1, .2, .45, .12, .1, .03]),
        "max_delay_6m": rng.choice([0, 1, 2, 4], n, p=[.6, .1, .25, .05]),
        "delay_months_latest": rng.choice([0, 1, 2], n, p=[.75, .15, .1]),
        "utilisation_latest": rng.uniform(-0.05, 1.2, n),
        "payment_ratio_avg": np.where(rng.uniform(size=n) < .05, np.nan, rng.uniform(0, 1.5, n)),
        "months_inactive_6m": rng.choice([0, 2, 6], n, p=[.85, .12, .03]),
        "education_group": rng.choice(["graduate_school", "university", "high_school", "other_unknown"], n,
                                      p=[.35, .45, .17, .03]),
        "marital_status_group": rng.choice(["married", "single", "other_unknown"], n, p=[.45, .53, .02]),
    })
    frame["target"] = (rng.uniform(size=n) < 0.15 + 0.4 * (frame["max_delay_6m"] >= 2)).astype(int)
    base = phase1_artefacts
    artefacts.write_frame(base, "eda/segment_rates.parquet", segment_rates(frame, spec))
    artefacts.write_frame(base, "eda/portfolio_kpis.parquet", portfolio_kpis(frame))
    artefacts.update_manifest(base, "features", {"build_id": "b", "sql_sha256": "c" * 64, "rows": 3000,
                                                 "s0": ["a"] * 5, "s1": ["a"] * 29, "source_kind": "synthetic"})
    artefacts.update_manifest(base, "eda", {"eda_id": "e", "partitions": ["train"], "source_kind": "synthetic"})
    return base, frame


def test_portfolio_with_train_segment_analysis(phase2_artefacts):
    _, frame = phase2_artefacts
    at = _run(APP / "modules" / "02_portfolio_overview.py")
    html = _html(at)
    kpis = _kpis(at)
    assert kpis["Accounts"] == f"{len(frame):,}"
    assert kpis["Default rate"] == f"{100 * frame['target'].mean():.1f}%"
    assert "Train partition only." in html
    assert "Not available yet: segment default rates" not in html
    assert "Segments at a glance" in html and "Vs average" in html
    assert at.get("vega_lite_chart"), "segment chart rendered"
    at.button_group[0].set_value("education").run()   # switch segment
    assert not at.exception
    assert "Graduate school" in _html(at)


def test_home_reports_pipeline_progress(phase2_artefacts):
    at = _run(APP / "modules" / "00_home.py")
    kpis = _kpis(at)
    assert kpis["Rows loaded"] == "3,000"
    assert kpis["Features"] == "29"
    assert kpis["Models"] == "Not trained"
    assert "Partly available" not in _html(at), "Portfolio Overview is fully available once EDA has run"


def test_later_modules_stay_unavailable_after_phase1(phase1_artefacts):
    for path in MODULE_FILES[3:]:
        at = _run(path)
        assert "Not available yet" in _html(at) and not at.metric


def test_damaged_artefact_shows_error_not_traceback(phase1_artefacts):
    (phase1_artefacts / DQ_FILES["findings"]).write_bytes(b"not parquet")
    at = AppTest.from_file(str(APP / "modules" / "01_data_quality.py"), default_timeout=60).run()
    assert not at.exception
    assert at.error and "could not be displayed" in at.error[0].value
