"""FastAPI application: JSON endpoints under /api and the built React interface at /.

Start it with: python -m cri serve   (listens on 127.0.0.1:8000 by default)
"""

from __future__ import annotations

import hashlib
import hmac
import io
import os
import secrets
import time
import uuid
from dataclasses import asdict
from html import escape
from pathlib import Path

import pandas as pd
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from cri import __version__
from cri.api import jobs
from cri.api.service import MODEL_NAMES, READABLE, DatasetView, clean, list_all, records
from cri.datasets import list_datasets, make_key
from cri.errors import CRIError, DataValidationError
from cri.settings import Settings, load_database_settings, load_settings

PASSWORD_ENV = "CRI_APP_PASSWORD"
READ_ONLY_ENV = "CRI_READ_ONLY"
PUBLIC_DEMO_ENV = "CRI_PUBLIC_DEMO"
READ_ONLY_MESSAGE = ("This online copy is view-only. To upload data or run the analyses, "
                     "use the app on your own computer.")
COOKIE = "cri_session"


class Login(BaseModel):
    password: str


class Mapping(BaseModel):
    header: str = "auto"
    delimiter: str = "auto"
    sheet: str | None = None
    name: str
    key: str | None = None
    roles: dict[str, str]
    outcome: str
    positive: list[str]
    negative: list[str]
    business: dict[str, str | None] = {}
    entity_label: str = "loan"
    currency: str = ""
    description: str = ""


def get_settings() -> Settings:
    return load_settings()


def _view(key: str, settings: Settings) -> DatasetView:
    if key not in {d["key"] for d in list_datasets(settings)}:
        raise HTTPException(404, f"Unknown dataset '{key}'")
    try:
        return DatasetView(settings, key)
    except CRIError as exc:
        raise HTTPException(409, str(exc)) from exc


# --------------------------------------------------------------------------------
# optional password (set CRI_APP_PASSWORD in .env to require it)

_SECRET = secrets.token_bytes(32)


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes")


def _read_only() -> bool:
    return _flag(READ_ONLY_ENV)


def is_public_demo() -> bool:
    """Open to everyone without a password. Only a view-only copy can be: otherwise it is ignored."""
    return _flag(PUBLIC_DEMO_ENV) and _read_only()


def _password() -> str | None:
    if is_public_demo():
        return None
    return os.environ.get(PASSWORD_ENV) or None


def _token(password: str) -> str:
    return hmac.new(_SECRET, password.encode(), hashlib.sha256).hexdigest()


def create_app() -> FastAPI:
    app = FastAPI(title="Credit Risk Intelligence API", version=__version__, docs_url="/api/docs",
                  openapi_url="/api/openapi.json")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        pw = _password()
        path = request.url.path
        if pw and path.startswith("/api/") and path not in ("/api/health", "/api/login"):
            if not hmac.compare_digest(request.cookies.get(COOKIE, ""), _token(pw)):
                return JSONResponse({"detail": "Sign in required"}, status_code=401)
        # A view-only copy has no database: refuse everything that would change data, before any
        # upload is read. Signing in is the only write it needs.
        if _read_only() and request.method not in ("GET", "HEAD", "OPTIONS") and path != "/api/login":
            return JSONResponse({"detail": READ_ONLY_MESSAGE}, status_code=403)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    @app.exception_handler(CRIError)
    async def cri_error(_: Request, exc: CRIError):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    # -- session ---------------------------------------------------------------------
    @app.get("/api/health")
    def health():
        return {"version": __version__, "auth_required": bool(_password())}

    @app.post("/api/login")
    def login(body: Login, request: Request, response: Response):
        pw = _password()
        if not pw:
            return {"ok": True}
        if not hmac.compare_digest(body.password, pw):
            time.sleep(0.5)
            raise HTTPException(401, "Wrong password")
        https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        response.set_cookie(COOKIE, _token(pw), httponly=True, samesite="strict", secure=https)
        return {"ok": True}

    @app.get("/api/session")
    def session():
        return {"ok": True}

    # -- datasets --------------------------------------------------------------------
    @app.get("/api/datasets")
    def datasets(settings: Settings = Depends(get_settings)):
        return {"datasets": list_all(settings), "default": settings.active_dataset,
                "read_only": _read_only()}

    @app.get("/api/datasets/{key}")
    def dataset(key: str, settings: Settings = Depends(get_settings)):
        v = _view(key, settings)
        return {**v.summary(), "job": jobs.active_job(key)}

    @app.delete("/api/datasets/{key}")
    def delete_dataset(key: str, settings: Settings = Depends(get_settings)):
        v = _view(key, settings)
        if v.ds.kind != "uploaded":
            raise HTTPException(400, "The built-in dataset cannot be deleted")
        if jobs.active_job(key):
            raise HTTPException(409, "An analysis run is in progress for this dataset")
        from cri.uploads import delete_upload
        delete_upload(settings, load_database_settings(settings.root), key)
        return {"deleted": key}

    @app.post("/api/datasets/{key}/run")
    def run(key: str, settings: Settings = Depends(get_settings)):
        _view(key, settings)
        return jobs.start(settings, key)

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str):
        if job_id not in jobs.JOBS:
            raise HTTPException(404, "Unknown run")
        return jobs.JOBS[job_id]

    @app.get("/api/datasets/{key}/results/{stage}/{name}")
    def result(key: str, stage: str, name: str, settings: Settings = Depends(get_settings)):
        if name not in READABLE.get(stage, set()):
            raise HTTPException(404, "Unknown result")
        v = _view(key, settings)
        frame = v.findings() if (stage, name) == ("dq", "findings") else v.frame(f"{stage}/{name}.parquet")
        if frame is None:
            return {"available": False, "rows": []}
        if "feature" in frame.columns and "label" not in frame.columns:
            frame = frame.assign(label=frame["feature"].map(lambda f: v.label(str(f))))
        frame = v.with_missing_wording(frame)
        return {"available": True, "rows": records(frame)}

    @app.get("/api/datasets/{key}/manifest")
    def manifest(key: str, settings: Settings = Depends(get_settings)):
        return _view(key, settings).manifest

    @app.get("/api/datasets/{key}/labels")
    def labels(key: str, settings: Settings = Depends(get_settings)):
        v = _view(key, settings)
        return {"features": {f.name: {"label": f.label, "kind": f.kind, "family": f.family,
                                      "description": f.description} for f in v.ds.features},
                "levels": v.level_names(), "models": MODEL_NAMES}

    @app.get("/api/datasets/{key}/portfolio")
    def portfolio(key: str, settings: Settings = Depends(get_settings)):
        return _view(key, settings).portfolio()

    @app.get("/api/datasets/{key}/customers")
    def customers(key: str, band: str | None = None, flagged: bool | None = None, q: str | None = None,
                  partition: str | None = None, sort: str = "pd", desc: bool = True,
                  offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500),
                  top: int | None = Query(None, ge=1), settings: Settings = Depends(get_settings)):
        return _view(key, settings).watchlist(band=band, flagged=flagged, q=q, partition=partition, sort=sort,
                                              desc=desc, offset=offset, limit=limit, top=top)

    @app.get("/api/datasets/{key}/customers/{entity_id}")
    def customer(key: str, entity_id: int, settings: Settings = Depends(get_settings)):
        out = _view(key, settings).customer(entity_id)
        if out is None:
            raise HTTPException(404, "No customer with that ID has been scored")
        return out

    @app.get("/api/datasets/{key}/simulate")
    def simulate(key: str, loss: float | None = Query(None, gt=0), margin: float | None = Query(None, gt=0),
                 limit: float | None = Query(None, gt=0, lt=1), settings: Settings = Depends(get_settings)):
        if limit is None:
            if loss is None or margin is None:
                raise HTTPException(400, "Give either a limit, or a loss and a margin")
            limit = margin / (loss + margin)
        v = _view(key, settings)
        return {**v.simulate(limit), "loss": loss, "margin": margin}

    @app.get("/api/datasets/{key}/limit-curve")
    def limit_curve(key: str, settings: Settings = Depends(get_settings)):
        return {"rows": _view(key, settings).curve()}

    @app.get("/api/datasets/{key}/alerts")
    def alerts(key: str, settings: Settings = Depends(get_settings)):
        return {"alerts": _view(key, settings).alerts()}

    # -- browsing and exports ----------------------------------------------------------
    def _browse_frame(v: DatasetView) -> pd.DataFrame | None:
        values = v.frame("explain/feature_values.parquet")
        scores = v.scores()
        if values is None:
            return None
        if scores is not None:
            values = values.merge(scores[["entity_id", "pd", "risk_band", "flagged"]], on="entity_id", how="left")
        return values

    @app.get("/api/datasets/{key}/data")
    def browse(key: str, q: str | None = None, sort: str | None = None, desc: bool = False,
               offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500),
               settings: Settings = Depends(get_settings)):
        v = _view(key, settings)
        frame = _browse_frame(v)
        if frame is None:
            return {"available": False, "total": 0, "columns": [], "rows": []}
        if q:
            frame = frame[frame["entity_id"].astype(str).str.contains(q.strip(), regex=False)]
        if sort and sort in frame.columns:
            frame = frame.sort_values(sort, ascending=not desc, na_position="last")
        cols = [{"key": c, "label": {"entity_id": "ID", "partition": "Group", "pd": "Chance of default",
                                     "risk_band": "Risk band", "flagged": "Over limit"}.get(c, v.label(c))}
                for c in frame.columns]
        return {"available": True, "total": int(len(frame)), "columns": cols,
                "rows": records(frame.iloc[offset:offset + limit])}

    def _csv(frame: pd.DataFrame, name: str) -> StreamingResponse:
        buf = io.StringIO()
        frame.to_csv(buf, index=False)
        return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                                 headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/datasets/{key}/export/{what}.csv")
    def export(key: str, what: str, band: str | None = None, flagged: bool | None = None,
               top: int | None = Query(None, ge=1), settings: Settings = Depends(get_settings)):
        v = _view(key, settings)
        if what == "scores":
            s = v.scores()
            if s is None:
                raise HTTPException(404, "Scores are not available yet. Run the analyses first.")
            top = v._top_drivers(s["entity_id"])
            s = s.assign(main_reasons=s["entity_id"].map(lambda e: "; ".join(top.get(e, []))))
            reasons = v.frame("explain/reasons.parquet")
            if reasons is not None:
                s = s.merge(reasons.rename(columns={f"reason_{i}": f"scorecard_reason_{i}" for i in (1, 2, 3)}),
                            on="entity_id", how="left")
                for i in (1, 2, 3):
                    s[f"scorecard_reason_{i}"] = s[f"scorecard_reason_{i}"].map(
                        lambda f: v.label(f) if isinstance(f, str) else f)
            return _csv(s, f"{key}_scores.csv")
        if what == "watchlist":
            s = v.scores()
            if s is None:
                raise HTTPException(404, "Scores are not available yet. Run the analyses first.")
            if band is None and flagged is None and top is None:
                flagged = True                      # default: every customer at or above the risk limit
            w = v.watchlist(band=band, flagged=flagged, top=top, limit=len(s))["rows"]
            frame = pd.DataFrame([{**{k: r[k] for k in ("id", "pd", "band", "exposure", "balance",
                                                        "amount_at_risk", "partition")},
                                   "reasons": "; ".join(r["reasons"])} for r in w])
            return _csv(frame, f"{key}_watchlist.csv")
        if what == "data":
            frame = _browse_frame(v)
            if frame is None:
                raise HTTPException(404, "Data is not available yet. Run the analyses first.")
            return _csv(frame, f"{key}_customers.csv")
        if what == "factors":
            f = v.frame("analysis/factors.parquet")
            if f is None:
                raise HTTPException(404, "Risk factors are not available yet.")
            return _csv(f, f"{key}_risk_factors.csv")
        raise HTTPException(404, "Unknown export")

    @app.get("/api/datasets/{key}/report", response_class=HTMLResponse)
    def report(key: str, settings: Settings = Depends(get_settings)):
        return HTMLResponse(_report_html(_view(key, settings)))

    # -- uploads ---------------------------------------------------------------------
    pending: dict[str, dict] = {}

    def _read(token: str, header: str, delimiter: str, sheet: str | None):
        from cri.onboarding import UploadError, read_upload
        item = pending.get(token)
        if not item:
            raise HTTPException(404, "The uploaded file has expired. Upload it again.")
        try:
            return read_upload(item["data"], item["name"], sheet, header=header, delimiter=delimiter)
        except UploadError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/uploads")
    async def upload(file: UploadFile = File(...)):
        data = await file.read()
        token = uuid.uuid4().hex
        while len(pending) >= 4:
            pending.pop(next(iter(pending)))
        pending[token] = {"data": data, "name": file.filename or "upload.csv"}
        return {"token": token, "name": pending[token]["name"], "bytes": len(data)}

    @app.post("/api/uploads/{token}/inspect")
    def inspect(token: str, header: str = Form("auto"), delimiter: str = Form("auto"),
                sheet: str | None = Form(None), settings: Settings = Depends(get_settings)):
        from cri.onboarding import (BUSINESS_FIELDS, ROLE_LABELS, ROLES, outcome_values, profile_columns,
                                    suggest_mapping)
        frame, info = _read(token, header, delimiter, sheet)
        profile = profile_columns(frame)
        sug = suggest_mapping(frame, profile)
        counts = {}
        for col in frame.columns:
            if frame[col].nunique(dropna=True) <= 12:
                vc = frame[col].dropna().map(lambda x: str(int(x)) if isinstance(x, float) and x.is_integer()
                                             else str(x)).value_counts()
                counts[col] = [{"value": k, "count": int(n)} for k, n in vc.items()]
        taken = {d["key"] for d in list_datasets(settings)}
        name = Path(info.name).stem.replace("_", " ").replace("-", " ").strip().capitalize() or "Uploaded data"
        return {"info": {k: clean(v) if not isinstance(v, tuple) else list(v) for k, v in asdict(info).items()},
                "profile": records(profile), "suggestion": sug, "value_counts": counts,
                "outcome_values": {c: outcome_values(frame[c]) for c in counts},
                "preview": records(frame.head(50).astype(object).where(frame.head(50).notna(), None)),
                "roles": list(ROLES), "role_labels": ROLE_LABELS, "business_fields": BUSINESS_FIELDS,
                "suggested_name": name, "suggested_key": make_key(name, taken)}

    def _choice(m: Mapping, settings: Settings):
        from cri.onboarding import MappingChoice
        taken = {d["key"] for d in list_datasets(settings)}
        return MappingChoice(name=m.name.strip() or "Uploaded data", key=m.key or make_key(m.name, taken),
                             roles=m.roles, outcome=m.outcome, positive=m.positive, negative=m.negative,
                             business={k: v for k, v in m.business.items() if v}, entity_label=m.entity_label,
                             currency=m.currency, description=m.description)

    @app.post("/api/uploads/{token}/validate")
    def validate(token: str, m: Mapping, settings: Settings = Depends(get_settings)):
        from cri.onboarding import validate_mapping
        frame, _ = _read(token, m.header, m.delimiter, m.sheet)
        findings = validate_mapping(frame, _choice(m, settings))
        return {"findings": [asdict(f) for f in findings],
                "blocking": any(f.severity == "error" for f in findings)}

    @app.post("/api/uploads/{token}/save")
    def save(token: str, m: Mapping, settings: Settings = Depends(get_settings)):
        from cri.uploads import save_upload
        frame, info = _read(token, m.header, m.delimiter, m.sheet)
        choice = _choice(m, settings)
        try:
            result = save_upload(settings, load_database_settings(settings.root), frame, info, choice)
        except DataValidationError as exc:
            return JSONResponse({"detail": str(exc), "findings": [asdict(f) for f in exc.findings]},
                                status_code=422)
        pending.pop(token, None)
        job = jobs.start(settings, choice.key)
        return {"key": choice.key, "job": job, "rows": clean(result.get("rows")) if isinstance(result, dict)
                else None}

    # -- the React interface -----------------------------------------------------------
    dist = Path(settings_root()) / "web" / "dist"
    if (dist / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            target = (dist / path).resolve()
            if path and target.is_file() and dist.resolve() in target.parents:
                return FileResponse(target)
            return FileResponse(dist / "index.html")
    else:
        @app.get("/", include_in_schema=False)
        def missing_ui():
            return HTMLResponse("<h1>Credit Risk Intelligence API</h1><p>The interface has not been built. "
                                "Run <code>npm install</code> and <code>npm run build</code> in the "
                                "<code>web</code> folder, or use <a href='/api/docs'>the API docs</a>.</p>")
    return app


def settings_root() -> Path:
    try:
        return load_settings().root
    except CRIError:
        return Path(__file__).resolve().parents[3]


# --------------------------------------------------------------------------------
# printable one-page summary (the browser's Print > Save as PDF makes the PDF)

def _pct(v, digits=1) -> str:
    return "–" if v is None else f"{v * 100:.{digits}f}%"


def _num(v) -> str:
    return "–" if v is None else f"{v:,.0f}"


def _report_html(v: DatasetView) -> str:
    s = v.summary()
    p = v.portfolio() if v.stage_ready("explain") else None
    cur = escape(s["currency"] or "")
    rows = []
    if p and p["scored"]:
        a, h = p["scored"]["all"], p["scored"]["held_out"]
        rows += [("Customers scored", _num(a["accounts"])),
                 ("Expected default rate (customers the models never trained on)", _pct(h["expected_default_rate"])),
                 ("Customers at or above the risk limit", f'{_num(a["flagged"])} ({_pct(a["flagged_share"])})'),
                 ("Total credit limits", f'{cur} {_num(a["exposure"])}'),
                 ("Expected loss on current balances", f'{cur} {_num(a["balance_at_risk"])}'
                  if a["balance_at_risk"] is not None else "No balance field"),
                 ("Upper bound: expected loss if limits were fully drawn", f'{cur} {_num(a["limit_at_risk"])}')]
    if p and p["observed"]:
        o = p["observed"]
        rows.append(("Observed default rate (analysis sample)",
                     f'{_pct(o["default_rate"])} ({_pct(o["ci_low"])} to {_pct(o["ci_high"])})'))
    if p and p["test_auc"]:
        t = p["test_auc"]
        rows.append(("Ranking accuracy on unseen test customers (AUC)",
                     f'{t["value"]:.3f} ({t["ci_low"]:.3f} to {t["ci_high"]:.3f})'))
    m = s.get("model") or {}
    if m:
        rows.append(("Risk limit", f'{_pct(m["risk_limit"])} (loss {m["loss"]:g} : margin {m["margin"]:g})'))
    table = "".join(f"<tr><th>{escape(k)}</th><td>{escape(val)}</td></tr>" for k, val in rows)
    bands = ""
    if p and p["bands"]:
        bands = "".join(f"<tr><td>{escape(b['band'])} ({escape(b['range'])})</td><td>{_num(b['accounts'])}</td>"
                        f"<td>{_pct(b['share'])}</td></tr>" for b in p["bands"])
        bands = f"<h2>Risk bands</h2><table><tr><th>Band</th><th>Customers</th><th>Share</th></tr>{bands}</table>"
    groups = ""
    if p and p["attention"]:
        groups = "".join(f"<li>{escape(g['segment_title'])}: {escape(str(g['level']))}, default rate "
                         f"{_pct(g['default_rate'])}</li>" for g in p["attention"])
        groups = f"<h2>Groups that need attention</h2><ul>{groups}</ul>"
    drivers = ""
    if p and p["drivers"]:
        drivers = "".join(f"<li>{escape(d['label'])}: {escape(d['strength'].lower())}, "
                          f"{escape(d['direction'].lower())}</li>" for d in p["drivers"])
        drivers = f"<h2>Strongest risk factors</h2><ol>{drivers}</ol>"
    alerts = "".join(f"<li><b>{escape(a['title'])}</b> {escape(str(a.get('detail') or ''))}</li>"
                     for a in v.alerts()[:6])
    alerts = f"<h2>Alerts</h2><ul>{alerts}</ul>" if alerts else ""
    sha = escape((m.get("sha256") or "")[:16])
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>{escape(s['name'])}: risk summary</title>
<style>
body{{font-family:Inter,Segoe UI,system-ui,sans-serif;color:#0f172a;max-width:780px;margin:32px auto;padding:0 24px}}
h1{{font-size:22px;margin:0}} h2{{font-size:15px;margin:24px 0 8px;color:#1e3a8a}}
.sub{{color:#64748b;font-size:13px;margin:4px 0 20px}} table{{border-collapse:collapse;width:100%;font-size:13px}}
th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid #e2e8f0}} th{{font-weight:600;width:60%}}
li{{font-size:13px;margin:4px 0}} .foot{{margin-top:28px;font-size:11px;color:#94a3b8}}
@media print{{body{{margin:0}}}}
</style></head><body>
<h1>{escape(s['name'])}: credit risk summary</h1>
<div class="sub">Credit Risk Intelligence · {escape(str(s.get('rows') or ''))} records ·
{escape(s.get('source_kind') or '')} data</div>
<table>{table}</table>{bands}{groups}{drivers}{alerts}
<div class="foot">Predicted figures use the frozen model {escape(MODEL_NAMES.get(m.get('primary'), ('',))[0])}
(bundle {sha}…). Model accuracy is measured only on customers the models never trained on.
Use your browser's Print command and choose Save as PDF to keep a copy.</div>
</body></html>"""


app = create_app()
