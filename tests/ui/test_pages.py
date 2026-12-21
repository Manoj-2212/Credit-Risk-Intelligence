"""Streamlit AppTest tests for both modes.

* Without results, every page loads in both modes and shows its not-available state
  (never a placeholder number).
* Navigation: Business Mode is the default and hides the analyst tools.
* With full results from the real pipeline on PostgreSQL 18 (the UCI specification on
  synthetic data, and an uploaded Kaggle-like file), every page loads in both modes and
  shows the figures it should. These are skipped, and reported as skipped, when the
  database is not reachable.
"""

import os
import sys
import uuid
from pathlib import Path

import numpy as np  # noqa: F401  (used by the fixture below)
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from cri import artefacts
from cri.ingest import DQ_FILES, _write_dq_artefacts
from cri.profiling import code_values, column_profile  # noqa: F401
from cri.split import make_split, summarise
from cri.synthetic import generate_frame
from cri.ui.registry import PAGES, navigation_plan
from cri.validation import coerce_types, validate

APP = Path(__file__).resolve().parents[2] / "app"
REPO = APP.parent
MODULE_FILES = sorted((APP / "modules").glob("*.py"))
MODES = ("Business", "Analyst")


def _html(at: AppTest) -> str:
    return " ".join(str(getattr(el, "proto", "")) for el in at.get("html")).replace('\\"', '"')


def _run(path: Path, mode: str = "Business", dataset: str | None = None) -> AppTest:
    at = AppTest.from_file(str(path), default_timeout=120)
    at.session_state["cri_mode"] = mode
    if dataset:
        at.session_state["cri_dataset"] = dataset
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




# --------------------------------------------------------------------------------
# navigation and modes

def test_every_page_has_a_module_file():
    names = {p.name for p in MODULE_FILES}
    assert {p.file for p in PAGES} == names


def test_business_mode_hides_analyst_tools_and_analyst_mode_lists_each_page_once():
    business = [p.slug for group in navigation_plan(False).values() for p in group]
    analyst = [p.slug for group in navigation_plan(True).values() for p in group]
    assert not any(p.analyst_only and p.slug in business for p in PAGES)
    assert len(business) == 9
    assert sorted(analyst) == sorted(p.slug for p in PAGES) and len(analyst) == len(set(analyst))
    assert [p.slug for p in navigation_plan(True)["Analyst tools"]] == ["statistics", "validation", "features"]


def test_business_names_differ_from_analyst_names():
    assert next(p for p in PAGES if p.slug == "risk_limit").title(False) == "Lending Risk Limit"
    assert next(p for p in PAGES if p.slug == "risk_limit").title(True) == "Cutoff Simulator"


def test_main_defaults_to_business_mode(empty_artefacts):
    at = AppTest.from_file(str(APP / "main.py"), default_timeout=120).run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["cri_mode"] == "Business"


def test_main_runs_in_analyst_mode(empty_artefacts):
    _run(APP / "main.py", "Analyst")


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("path", MODULE_FILES, ids=lambda p: p.stem)
def test_every_page_has_an_empty_state(empty_artefacts, path, mode):
    at = _run(path, mode)
    html = _html(at)
    if path.stem != "08_datasets":
        assert "Not available yet" in html
        assert 'class="cri-kpis"' not in html, "no figures may appear before their results exist"
    if mode == "Analyst":
        assert "Analyst mode" in html


# --------------------------------------------------------------------------------
# Phase 1 data health (no database needed)

def _kpis(at: AppTest) -> dict[str, str]:
    import re
    cells = re.findall(r'class="l">([^<]+)</div><div class="v">(?:<span[^>]*></span>)?([^<]+)<', _html(at))
    return {label: value for label, value in cells}


def test_data_health_with_phase1_artefacts(phase1_artefacts):
    at = _run(APP / "modules" / "07_data_health.py")
    kpis = _kpis(at)
    assert kpis["Rows loaded"] == "3,000"
    assert kpis["Blocking errors"] == "0"
    assert "Synthetic data." in _html(at)


def test_damaged_artefact_shows_error_not_traceback(phase1_artefacts):
    (phase1_artefacts / DQ_FILES["findings"]).write_bytes(b"not parquet")
    at = AppTest.from_file(str(APP / "modules" / "07_data_health.py"), default_timeout=60).run()
    assert not at.exception
    assert at.error and "could not be displayed" in at.error[0].value


# --------------------------------------------------------------------------------
# full results from the real pipeline (PostgreSQL 18)

@pytest.fixture(scope="module")
def full_results(db_settings, tmp_path_factory):
    """Run the whole pipeline for the UCI specification (synthetic rows) and for an
    uploaded Kaggle-like file, in a throwaway database and temporary folders."""
    import dataclasses
    import shutil

    import psycopg
    from psycopg import sql

    from cri.datasets import load_dataset
    from cri.features import run_features
    from cri.ingest import run_ingest
    from cri.onboarding import MappingChoice, profile_columns, read_upload, suggest_mapping
    from cri.pipeline import run_all
    from cri.settings import load_settings
    from cri.spec import load_spec
    from cri.synthetic import write_source_csv
    from cri.uploads import save_upload

    sys.path.insert(0, str(REPO / "tests"))
    from kaggle_like import credit_risk_frame

    tmp = tmp_path_factory.mktemp("ui_full")
    ddir = tmp / "datasets"
    ddir.mkdir()
    for p in (REPO / "datasets").glob("*.toml"):
        shutil.copy(p, ddir / p.name)
    env = {"CRI_ARTEFACTS_DIR": str(tmp / "artefacts"), "CRI_DATASETS_DIR": str(ddir),
           "CRI_DATA_DIR": str(tmp / "data"), "CRI_LOGS_DIR": str(tmp / "logs")}
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    name = f"cri_ui_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(db_settings.conninfo("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        settings = load_settings(REPO)
        spec = load_spec(ddir / "uci_credit_card.toml")
        path = write_source_csv(spec, settings.data_dir / "synthetic.csv", n_rows=3000, seed=5)
        run_ingest(settings, db_settings, spec, path, "synthetic", dbname=name)
        run_features(settings, db_settings, spec, dbname=name)
        run_all(settings, db_settings, load_dataset(settings, spec.key), dbname=name)

        df, info = read_upload(credit_risk_frame(2500).to_csv(index=False).encode(), "credit_risk_dataset.csv")
        sug = suggest_mapping(df, profile_columns(df))
        choice = MappingChoice(name="Kaggle credit risk", key="u_kaggle_credit", roles=sug["roles"],
                               outcome=sug["outcome"], positive=sug["positive"], negative=sug["negative"],
                               business=sug["business"])
        save_upload(settings, db_settings, df, info, choice, dbname=name)
        run_all(settings, db_settings, load_dataset(settings, "u_kaggle_credit"), dbname=name)
        yield dataclasses.replace(settings)
    finally:
        with psycopg.connect(db_settings.conninfo("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@pytest.mark.parametrize("dataset", ["uci_credit_card", "u_kaggle_credit"])
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("path", MODULE_FILES, ids=lambda p: p.stem)
def test_every_page_with_full_results(full_results, path, mode, dataset):
    at = _run(path, mode, dataset)
    html = _html(at)
    assert "Not available yet" not in html, f"{path.stem} is missing results it should have"
    assert "Traceback" not in html


def test_portfolio_figures_come_from_the_results(full_results):
    at = _run(APP / "modules" / "00_portfolio.py", dataset="uci_credit_card")
    kpis = _kpis(at)
    base = full_results.dataset_artefacts("uci_credit_card")
    k = pd.read_parquet(base / "eda" / "portfolio_kpis.parquet").iloc[0]
    assert kpis["Accounts in default"] == f"{100 * k['default_rate']:.1f}%"
    assert kpis["Accounts in portfolio"] == "3,000"
    html = _html(at)
    assert "Key findings" in html and "Synthetic data." in html


def test_uploaded_dataset_explains_what_is_unavailable(full_results):
    at = _run(APP / "modules" / "00_portfolio.py", dataset="u_kaggle_credit")
    html = _html(at)
    assert "A trend over time is not available for this dataset" in html
    assert "Loans in portfolio" in html


def test_model_page_reads_test_metrics_in_both_modes(full_results):
    business = _html(_run(APP / "modules" / "04_risk_models.py", "Business", "uci_credit_card"))
    analyst = _html(_run(APP / "modules" / "04_risk_models.py", "Analyst", "uci_credit_card"))
    assert "What the test shows" in business and "Ranking accuracy" in business
    assert "ROC-AUC" in analyst and "Cal. slope" in analyst


def test_risk_limit_slider_starts_at_the_frozen_limit(full_results):
    at = _run(APP / "modules" / "05_risk_limit.py", dataset="uci_credit_card")
    assert at.select_slider[0].value == pytest.approx(1 / 6, abs=1e-3)
    at.select_slider[0].set_value(0.3).run()
    assert not at.exception
    assert "Your limit" in _html(at) and "30%" in _html(at)


def test_customer_explanation_finds_a_customer_by_id(full_results):
    at = _run(APP / "modules" / "03_customer_explanation.py", dataset="uci_credit_card")
    at.text_input(key="exp_id").set_value("17").run()
    assert not at.exception
    assert "Account 17" in _html(at)
