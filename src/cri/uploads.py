"""Load an uploaded, mapped dataset into PostgreSQL 18, isolated from every other dataset.

Each uploaded dataset gets:
  raw.<key>                 typed table (entity_id, source_id, target, mapped columns)
  features.<key>_client     view of the risk factors (never the target or sensitive columns)
  datasets/user/<key>.json  the saved mapping
  artefacts/<key>/          its own outputs
Keys of uploaded datasets start with "u_", so they can never collide with a
specification dataset such as uci_credit_card. Saving again under the same key replaces
only that dataset.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import uuid

import pandas as pd
from psycopg import sql

from cri import __version__, artefacts
from cri.datasets import KEY_RE, UPLOAD_PREFIX, config_path, load_dataset, spec_keys, user_dir
from cri.db import apply_migrations, connect
from cri.errors import ConfigError, DataValidationError
from cri.ingest import DQ_FILES
from cri.logging_setup import get_logger
from cri.onboarding import FileInfo, MappingChoice, build_config, materialise, profile_columns, validate_mapping
from cri.settings import DatabaseSettings, Settings
from cri.validation import Finding, findings_frame, has_errors

log = get_logger("uploads")

SQL_TYPES = {"numeric": "double precision", "text": "text", "date": "date"}


def check_key(settings: Settings, key: str) -> None:
    if not KEY_RE.match(key) or not key.startswith(UPLOAD_PREFIX):
        raise ConfigError(f"'{key}' is not a valid key for an uploaded dataset (it must start with '{UPLOAD_PREFIX}')")
    if key in spec_keys(settings):
        raise ConfigError(f"'{key}' belongs to a built-in dataset and cannot be replaced by an upload")


def _config_sha(config: dict) -> str:
    stable = {k: v for k, v in config.items() if k != "saved_at"}
    return hashlib.sha256(json.dumps(stable, sort_keys=True, default=str).encode()).hexdigest()


def _profile_artefact(frame: pd.DataFrame, typed: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Column profile in the layout the Data Health page already reads."""
    prof = profile_columns(frame)
    by_source = {c["source"]: c for c in config["columns"]}
    rows = []
    for r in prof.itertuples():
        c = by_source.get(r.column)
        role = c["role"] if c else ("outcome" if r.column == config["outcome"]["column"] else
                                    "identifier" if r.column == config.get("identifier") else "excluded")
        neg = None
        if c and c.get("type") == "numeric":
            x = pd.to_numeric(typed[c["name"]], errors="coerce")
            neg = float((x < 0).mean())
        rows.append({"column": c["name"] if c else r.column, "source_column": r.column, "role": role,
                     "type": c.get("type", r.detected) if c else r.detected, "month": None,
                     "missing_share": r.missing_share, "distinct": r.distinct, "min": r.min, "median": r.median,
                     "max": r.max, "negative_share": neg, "undocumented_share": None,
                     "description": r.unusual_note or f"Detected as {r.detected}"})
    return pd.DataFrame(rows)


def save_upload(settings: Settings, db: DatabaseSettings, frame: pd.DataFrame, info: FileInfo,
                choice: MappingChoice, *, replace: bool = False, dbname: str | None = None) -> dict:
    """Validate, load, create the feature view and save the configuration. Raises
    DataValidationError (with the findings) when the mapping has blocking errors."""
    check_key(settings, choice.key)
    path = config_path(settings, choice.key)
    if path.exists() and not replace:
        raise ConfigError(f"A dataset with key '{choice.key}' already exists. Choose another name or replace it.")
    findings = validate_mapping(frame, choice)
    if has_errors(findings):
        raise DataValidationError("The mapping has blocking errors", findings)
    config = build_config(choice, info)
    typed = materialise(frame, config)           # also records each column's stored type in config
    config_sha = _config_sha(config)
    key = choice.key
    run_id = str(uuid.uuid4())
    cols = config["columns"]
    feature_cols = [c["name"] for c in cols if c["role"] in ("numeric", "category")]

    with connect(db, dbname) as conn:
        apply_migrations(conn, settings.migrations_dir)
        with conn.transaction():
            conn.execute(sql.SQL("DROP TABLE IF EXISTS {} CASCADE").format(sql.Identifier("raw", key)))
            col_defs = [sql.SQL("entity_id bigint PRIMARY KEY"), sql.SQL("source_id text"),
                        sql.SQL("target smallint CHECK (target IN (0, 1))")]
            col_defs += [sql.SQL("{} {}").format(sql.Identifier(c["name"]), sql.SQL(SQL_TYPES[c["type"]]))
                         for c in cols]
            conn.execute(sql.SQL("CREATE TABLE {} ({})").format(sql.Identifier("raw", key),
                                                               sql.SQL(", ").join(col_defs)))
            names = ["entity_id", "source_id", "target"] + [c["name"] for c in cols]
            copy = sql.SQL("COPY {} ({}) FROM STDIN").format(
                sql.Identifier("raw", key), sql.SQL(", ").join(sql.Identifier(n) for n in names))
            with conn.cursor() as cur:
                with cur.copy(copy) as cp:
                    for row in typed[names].itertuples(index=False, name=None):
                        cp.write_row([_py(v) for v in row])
            # reconcile: rows, defaults, non-defaults and every numeric column's sum
            checks = [("rows", float(len(typed)), sql.SQL("count(*)")),
                      ("defaults", float((typed["target"] == 1).sum()), sql.SQL("count(*) FILTER (WHERE target = 1)")),
                      ("non-defaults", float((typed["target"] == 0).sum()),
                       sql.SQL("count(*) FILTER (WHERE target = 0)"))]
            checks += [(f"sum of {c['name']}", float(pd.to_numeric(typed[c["name"]], errors="coerce").sum()),
                        sql.SQL("coalesce(sum({}), 0)").format(sql.Identifier(c["name"])))
                       for c in cols if c["type"] == "numeric"]
            got = conn.execute(sql.SQL("SELECT {} FROM {}").format(
                sql.SQL(", ").join(e for _, _, e in checks), sql.Identifier("raw", key))).fetchone()
            recon = pd.DataFrame({"item": [n for n, _, _ in checks], "source": [v for _, v, _ in checks],
                                  "database": [float(g) for g in got]})
            recon["matches"] = [math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-6)
                                for a, b in zip(recon["source"], recon["database"])]
            if not recon["matches"].all():
                raise DataValidationError(f"Reconciliation failed: {recon.loc[~recon['matches'], 'item'].tolist()}")
            findings.append(Finding("load.reconcile", "Database row count and column sums equal the file", "pass",
                                    detail=f"{len(typed):,} rows; {len(recon) - 1} totals compared"))

            view = sql.Identifier("features", f"{key}_client")
            conn.execute(sql.SQL("DROP VIEW IF EXISTS {} CASCADE").format(view))
            view_sql = sql.SQL("CREATE VIEW {} AS SELECT entity_id, {} FROM {}").format(
                view, sql.SQL(", ").join(sql.Identifier(c) for c in feature_cols), sql.Identifier("raw", key))
            conn.execute(view_sql)
            view_text = view_sql.as_string(conn)

            conn.execute(
                """INSERT INTO meta.ingest_runs (run_id, dataset_key, source_kind, source_file, source_sha256,
                   spec_sha256, source_rows, loaded_rows, status, app_version, finished_at, message)
                   VALUES (%s, %s, 'uploaded', %s, %s, %s, %s, %s, 'succeeded', %s, now(), NULL)""",
                (run_id, key, info.name, info.sha256, config_sha, len(frame), len(typed), __version__))
            conn.execute("DELETE FROM meta.column_mapping WHERE dataset_key = %s", (key,))
            mapping = [(key, 0, config["outcome"]["column"], "target", "code", "target", "Outcome (1 = default)")]
            mapping += [(key, i, c["source"], c["name"], c["type"], c["role"], c.get("label", ""))
                        for i, c in enumerate(cols, start=1)]
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO meta.column_mapping (dataset_key, ordinal, source_column, canonical_name, "
                                "column_type, role, description) VALUES (%s, %s, %s, %s, %s, %s, %s)", mapping)
                cur.executemany(
                    "INSERT INTO meta.data_quality_log (run_id, dataset_key, check_id, title, severity, column_name, "
                    "affected_rows, share, detail, treatment, reason) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    [(run_id, key, f.check_id, f.title, f.severity, f.column, f.affected_rows, f.share, f.detail,
                      f.treatment, f.reason) for f in findings])
            build_id = str(uuid.uuid4())
            sql_sha = hashlib.sha256(view_text.encode()).hexdigest()
            conn.execute("INSERT INTO meta.feature_builds (build_id, dataset_key, ingest_run_id, sql_sha256, "
                         "feature_rows, feature_columns) VALUES (%s, %s, %s, %s, %s, %s)",
                         (build_id, key, run_id, sql_sha, len(typed), json.dumps(["entity_id"] + feature_cols)))
            conn.execute(
                """INSERT INTO meta.datasets (dataset_key, name, kind, source_file, source_sha256, config, config_sha256)
                   VALUES (%s, %s, 'uploaded', %s, %s, %s, %s)
                   ON CONFLICT (dataset_key) DO UPDATE SET name = EXCLUDED.name, source_file = EXCLUDED.source_file,
                     source_sha256 = EXCLUDED.source_sha256, config = EXCLUDED.config,
                     config_sha256 = EXCLUDED.config_sha256, updated_at = now()""",
                (key, config["name"], info.name, info.sha256, json.dumps(config, default=str), config_sha))

    # configuration file (atomic), then artefacts
    user_dir(settings).mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(config, indent=2, default=str), encoding="utf-8")
    os.replace(tmp, path)
    base = settings.dataset_artefacts(key)
    artefacts.invalidate_after(base, "ingest")
    artefacts.write_frame(base, DQ_FILES["findings"], findings_frame(findings))
    artefacts.write_frame(base, DQ_FILES["profile"], _profile_artefact(frame, typed, config))
    artefacts.write_frame(base, DQ_FILES["reconciliation"], recon)
    (base / DQ_FILES["codes"]).unlink(missing_ok=True)
    sev = findings_frame(findings)["severity"].value_counts().to_dict()
    artefacts.update_manifest(base, "ingest", {
        "run_id": run_id, "status": "succeeded", "source_kind": "uploaded", "source_file": info.name,
        "source_sha256": info.sha256, "spec_sha256": config_sha, "rows": len(frame), "loaded_rows": len(typed),
        "dataset_name": config["name"], "severity_counts": sev,
        "labelled_rows": int(typed["target"].notna().sum())})
    (base / "features").mkdir(parents=True, exist_ok=True)
    (base / "features" / "feature_views.sql").write_text(view_text + ";\n", encoding="utf-8")
    ds = load_dataset(settings, key)
    artefacts.write_frame(base, "features/feature_catalog.parquet", _catalog(ds, typed))
    artefacts.update_manifest(base, "features", {
        "build_id": build_id, "sql_sha256": sql_sha, "ingest_run_id": run_id, "rows": len(typed),
        "s0": [], "s1": feature_cols, "source_kind": "uploaded"})
    log.info("Uploaded dataset saved", extra={"ctx": {"dataset": key, "rows": len(typed), "run_id": run_id}})
    return {"key": key, "run_id": run_id, "rows": len(typed), "findings": findings, "config": config}


def _catalog(ds, typed: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for order, f in enumerate(ds.features, start=1):
        s = typed[f.name]
        num = pd.to_numeric(s, errors="coerce") if f.kind == "numeric" else None
        rows.append({"order": order, "feature": f.name, "family": f.family, "kind": f.kind, "in_s0": False,
                     "in_s1": True, "description": f.description, "missing_share": float(s.isna().mean()),
                     "distinct": int(s.nunique(dropna=True)),
                     "min": float(num.min()) if num is not None and num.notna().any() else None,
                     "median": float(num.median()) if num is not None and num.notna().any() else None,
                     "max": float(num.max()) if num is not None and num.notna().any() else None,
                     "top_level": str(s.mode(dropna=True).iloc[0]) if f.kind == "category" and s.notna().any()
                     else None})
    return pd.DataFrame(rows)


def delete_upload(settings: Settings, db: DatabaseSettings, key: str, *, dbname: str | None = None) -> None:
    """Remove an uploaded dataset's tables, configuration and outputs (never a built-in one)."""
    check_key(settings, key)
    import shutil

    with connect(db, dbname) as conn:
        with conn.transaction():
            conn.execute(sql.SQL("DROP TABLE IF EXISTS {} CASCADE").format(sql.Identifier("raw", key)))
            conn.execute("DELETE FROM meta.datasets WHERE dataset_key = %s", (key,))
    config_path(settings, key).unlink(missing_ok=True)
    shutil.rmtree(settings.dataset_artefacts(key), ignore_errors=True)


def _py(v):
    if v is None or v is pd.NA or v is pd.NaT:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if hasattr(v, "item"):
        return v.item()
    return v
