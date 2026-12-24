"""The web API reads the pipeline's saved results correctly and adds nothing invented.

A small upload is run through the real pipeline on the throwaway PostgreSQL 18 database;
the API is then checked against the artefacts it reads."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from cri.api import app as api_app
from cri.datasets import load_dataset
from cri.pipeline import run_all

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kaggle_like import credit_risk_frame  # noqa: E402
from test_uploads_and_models import _upload, iso_settings  # noqa: E402,F401

KEY = "u_kaggle_credit"


@pytest.fixture
def client_and_base(iso_settings, db_settings, test_db):  # noqa: F811
    _upload(iso_settings, db_settings, test_db, credit_risk_frame(2500))
    run_all(iso_settings, db_settings, load_dataset(iso_settings, KEY), dbname=test_db)
    app = api_app.create_app()
    app.dependency_overrides[api_app.get_settings] = lambda: iso_settings
    return TestClient(app), iso_settings.dataset_artefacts(KEY)


def test_api_figures_match_saved_results(client_and_base):
    c, base = client_and_base
    scores = pd.read_parquet(base / "explain" / "scores.parquet")
    summary = c.get(f"/api/datasets/{KEY}").json()
    assert summary["ready"] and summary["stages_done"] == summary["stages_total"]
    limit = summary["model"]["risk_limit"]

    p = c.get(f"/api/datasets/{KEY}/portfolio").json()
    assert p["scored"]["all"]["accounts"] == len(scores)
    assert p["scored"]["all"]["flagged"] == int(scores["flagged"].sum())
    held = scores[scores["partition"] != "train"]
    assert p["scored"]["held_out"]["accounts"] == len(held), "training customers are left out of held-out figures"
    assert p["scored"]["held_out"]["expected_default_rate"] == pytest.approx(held["pd"].mean())
    assert sum(b["accounts"] for b in p["bands"]) == len(scores)

    sim = c.get(f"/api/datasets/{KEY}/simulate", params={"limit": limit}).json()
    assert sim["flagged"] == int((scores["pd"] >= limit).sum())
    assert c.get(f"/api/datasets/{KEY}/simulate", params={"loss": 5, "margin": 1}).json()["limit"] == pytest.approx(1 / 6)

    w = c.get(f"/api/datasets/{KEY}/customers", params={"limit": 20, "flagged": True}).json()
    assert w["total"] == int(scores["flagged"].sum())
    pds = [r["pd"] for r in w["rows"]]
    assert pds == sorted(pds, reverse=True) and all(r["flagged"] for r in w["rows"])

    # review queue sized to capacity: exactly the N highest chances of default
    q = c.get(f"/api/datasets/{KEY}/customers", params={"top": 50, "limit": 100}).json()
    assert q["total"] == 50
    assert min(r["pd"] for r in q["rows"]) >= scores["pd"].nlargest(50).min() - 1e-12
    assert all(":" in x for r in q["rows"] for x in r["reasons"]), "reasons carry the customer's value"
    vh = c.get(f"/api/datasets/{KEY}/customers", params={"band": "Very high", "limit": 1}).json()
    assert vh["total"] == int((scores["risk_band"] == "Very high").sum())
    csv = c.get(f"/api/datasets/{KEY}/export/watchlist.csv", params={"top": 50}).text
    assert len(csv.strip().splitlines()) == 51

    one = w["rows"][0]["id"]
    cust = c.get(f"/api/datasets/{KEY}/customers/{one}").json()
    assert cust["pd"] == pytest.approx(float(scores.set_index("entity_id").loc[one, "pd"]))
    assert cust["factors"] and set(cust["models"]) == {"logistic", "scorecard", "lightgbm"}
    assert c.get(f"/api/datasets/{KEY}/customers/999999999").status_code == 404

    csv = pd.read_csv(io.StringIO(c.get(f"/api/datasets/{KEY}/export/scores.csv").text))
    assert len(csv) == len(scores)
    wl = pd.read_csv(io.StringIO(c.get(f"/api/datasets/{KEY}/export/watchlist.csv").text))
    assert len(wl) == int(scores["flagged"].sum())
    assert c.get(f"/api/datasets/{KEY}/report").status_code == 200
    assert c.get(f"/api/datasets/{KEY}/results/models/cv_summary").json()["available"]
    assert c.get(f"/api/datasets/{KEY}/results/models/bundle").status_code == 404, "only listed results are served"
    assert c.get(f"/api/datasets/{KEY}/data", params={"limit": 5}).json()["total"] == len(scores)


def test_upload_inspection_and_leak_check_through_the_api(client_and_base):
    c, _ = client_and_base
    frame = credit_risk_frame(2500)
    frame["recovered_amount"] = frame["loan_status"] * 1000
    tok = c.post("/api/uploads", files={"file": ("loans.csv", frame.to_csv(index=False).encode())}).json()["token"]
    ins = c.post(f"/api/uploads/{tok}/inspect", data={"header": "auto", "delimiter": "auto"}).json()
    sug = ins["suggestion"]
    assert sug["outcome"] == "loan_status" and ins["info"]["rows"] == 2500
    roles = {**sug["roles"], "recovered_amount": "numeric"}
    body = {"name": "Leaky", "roles": roles, "outcome": "loan_status", "positive": sug["positive"],
            "negative": sug["negative"], "business": {}}
    v = c.post(f"/api/uploads/{tok}/validate", json=body).json()
    assert v["blocking"] and any(f["check_id"] == "map.leak_auc" and f["column"] == "recovered_amount"
                                 for f in v["findings"])


def test_password_is_required_when_configured(client_and_base, monkeypatch):
    c, _ = client_and_base
    monkeypatch.setenv("CRI_APP_PASSWORD", "s3cret")
    assert c.get("/api/datasets").status_code == 401
    assert c.get("/api/health").json()["auth_required"] is True
    assert c.post("/api/login", json={"password": "wrong"}).status_code == 401
    assert c.post("/api/login", json={"password": "s3cret"}).status_code == 200
    assert c.get("/api/datasets").status_code == 200


def test_public_demo_needs_no_password_but_only_when_view_only(client_and_base, monkeypatch):
    c, _ = client_and_base
    monkeypatch.setenv("CRI_APP_PASSWORD", "s3cret")
    monkeypatch.setenv("CRI_PUBLIC_DEMO", "1")
    c.cookies.clear()
    assert c.get("/api/datasets").status_code == 401, "a copy that can be changed stays protected"
    monkeypatch.setenv("CRI_READ_ONLY", "1")
    assert c.get("/api/health").json()["auth_required"] is False
    assert c.get("/api/datasets").status_code == 200
    assert c.post(f"/api/datasets/{KEY}/run").status_code == 403


def test_view_only_copy_refuses_every_change(client_and_base, monkeypatch):
    c, base = client_and_base
    monkeypatch.setenv("CRI_READ_ONLY", "1")
    monkeypatch.setenv("CRI_APP_PASSWORD", "s3cret")
    assert c.post(f"/api/datasets/{KEY}/run").status_code == 401, "signing in still comes first"
    assert c.post("/api/login", json={"password": "s3cret"}).status_code == 200
    listing = c.get("/api/datasets").json()
    assert listing["read_only"] is True
    for method, path in (("POST", f"/api/datasets/{KEY}/run"), ("DELETE", f"/api/datasets/{KEY}"),
                         ("POST", "/api/uploads"), ("POST", "/api/uploads/x/save")):
        r = c.request(method, path)
        assert r.status_code == 403 and "view-only" in r.json()["detail"], path
    assert (base / "explain" / "scores.parquet").is_file()
    assert c.get(f"/api/datasets/{KEY}/portfolio").status_code == 200
    monkeypatch.delenv("CRI_READ_ONLY")
    assert c.get("/api/datasets").json()["read_only"] is False
