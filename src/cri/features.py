"""Feature layer in PostgreSQL 18.

Three objects per dataset, rebuilt together in a fixed order:

1. clean.<key>            view: canonical columns, code groups and flags for undocumented codes
2. clean.<key>_monthly    view: one row per account per month (the six monthly blocks unpivoted)
3. features.<key>_client  materialised view: one row per account with every model feature
4. features.<key>_audit   view: sensitive attributes for the performance audit only

Why this is safe to build before splitting: every feature uses only that account's own
rows and never reads the default flag, so the value for an account does not depend on
which other accounts exist or on any label. Tests prove both properties
(subset invariance and label invariance). Anything that learns from data across
accounts (imputation, scaling, WoE bins) happens later, inside training folds.

The SQL is generated from the dataset specification's [features] mapping, so the same
feature library serves any dataset that maps onto a credit-card account
(credit limit + monthly repayment status, bill and payment).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass

import pandas as pd
import psycopg
from psycopg import sql

from cri import artefacts
from cri.db import apply_migrations, connect
from cri.errors import ArtefactMissingError, ConfigError, DataValidationError
from cri.logging_setup import get_logger
from cri.settings import DatabaseSettings, Settings
from cri.spec import ColumnSpec, DatasetSpec

log = get_logger("features")
FEATURE_FILES = ["features/feature_catalog.parquet", "features/feature_views.sql"]


@dataclass(frozen=True)
class FeatureDef:
    name: str
    family: str
    kind: str            # numeric | flag | category | count
    sets: tuple[str, ...]
    description: str


def feature_catalog(spec: DatasetSpec) -> list[FeatureDef]:
    m = _mapping(spec)
    thr = m["threshold"]
    profile = [
        FeatureDef("credit_limit", "Profile", "numeric", ("S0", "S1"), "Credit limit granted (NT$)"),
    ]
    for col in m["profile_categoricals"]:
        label = col.replace("_", " ")
        profile.append(FeatureDef(f"{col}_group", "Profile", "category", ("S0", "S1"),
                                  f"{label.capitalize()} grouped as declared in the specification"))
        profile.append(FeatureDef(f"{col}_undocumented", "Data-quality flag", "flag", ("S0", "S1"),
                                  f"1 if the {label} code is undocumented"))
    behaviour = [
        FeatureDef("status_latest_group", "Repayment", "category", ("S1",),
                   "Repayment status in the latest month, grouped"),
        FeatureDef("delay_months_latest", "Repayment", "numeric", ("S1",),
                   "Months of payment delay in the latest month (0 if not delayed)"),
        FeatureDef("max_delay_3m", "Repayment", "numeric", ("S1",), "Worst delay in the latest 3 months"),
        FeatureDef("max_delay_6m", "Repayment", "numeric", ("S1",), "Worst delay in the 6 observed months"),
        FeatureDef(f"months_delay{thr}plus_3m", "Repayment", "count", ("S1",),
                   f"Months with a delay of {thr}+ months, latest 3 months"),
        FeatureDef(f"months_delay{thr}plus_6m", "Repayment", "count", ("S1",),
                   f"Months with a delay of {thr}+ months, 6 months"),
        FeatureDef(f"months_since_delay{thr}plus", "Repayment", "numeric", ("S1",),
                   f"Months since the latest {thr}+ month delay (0 = latest month; NULL if none)"),
        FeatureDef("months_paid_duly_6m", "Repayment", "count", ("S1",), "Months coded 'paid duly' (-1)"),
        FeatureDef("months_no_consumption_6m", "Repayment", "count", ("S1",),
                   "Months coded -2 (undocumented; often read as no consumption)"),
        FeatureDef("months_revolving_6m", "Repayment", "count", ("S1",),
                   "Months coded 0 (undocumented; often read as revolving credit)"),
        FeatureDef("utilisation_latest", "Utilisation", "numeric", ("S1",), "Latest bill / credit limit"),
        FeatureDef("utilisation_avg_6m", "Utilisation", "numeric", ("S1",), "Mean of monthly bill / credit limit"),
        FeatureDef("utilisation_max_6m", "Utilisation", "numeric", ("S1",), "Highest monthly bill / credit limit"),
        FeatureDef("utilisation_trend_6m", "Utilisation", "numeric", ("S1",),
                   "Least-squares slope of utilisation per month (positive = rising)"),
        FeatureDef("bill_change_6m_rel_limit", "Utilisation", "numeric", ("S1",),
                   "(Latest bill - oldest bill) / credit limit"),
        FeatureDef("payment_ratio_latest", "Payment", "numeric", ("S1",),
                   "Latest payment / the bill it settles (NULL if that bill is zero or negative)"),
        FeatureDef("payment_ratio_avg", "Payment", "numeric", ("S1",),
                   "Mean payment / settled-bill ratio over months where it is defined"),
        FeatureDef("payment_ratio_min", "Payment", "numeric", ("S1",),
                   "Lowest payment / settled-bill ratio where defined"),
        FeatureDef("payment_ratio_months", "Payment", "count", ("S1",),
                   "Months where the payment ratio is defined"),
        FeatureDef("paid_to_billed_6m", "Payment", "numeric", ("S1",),
                   "Total paid / total positive bills (NULL if no positive bill)"),
        FeatureDef("paid_total_6m_rel_limit", "Payment", "numeric", ("S1",), "Total paid / credit limit"),
        FeatureDef("months_credit_balance_6m", "Activity", "count", ("S1",), "Months with a negative bill"),
        FeatureDef("months_inactive_6m", "Activity", "count", ("S1",), "Months with zero bill and zero payment"),
        FeatureDef("payment_ratio_undefined", "Data-quality flag", "flag", ("S1",),
                   "1 if no month has a defined payment ratio"),
    ]
    return profile + behaviour


# --------------------------------------------------------------------------------
# Specification mapping
# --------------------------------------------------------------------------------
def _mapping(spec: DatasetSpec) -> dict:
    f = spec.features
    required = ("credit_limit", "status_group", "bill_group", "paid_group")
    missing = [k for k in required if not f.get(k)]
    if missing:
        raise ConfigError(f"{spec.path.name}: [features] needs {missing}")
    by_group: dict[str, dict[str, ColumnSpec]] = {}
    for col in spec.by_role("monthly"):
        by_group.setdefault(col.group, {})[col.period] = col
    periods = [p.key for p in spec.periods]
    groups = {}
    for key in ("status_group", "bill_group", "paid_group"):
        cols = by_group.get(f[key], {})
        if set(cols) != set(periods):
            raise ConfigError(f"{spec.path.name}: monthly group '{f[key]}' must have one column per period")
        groups[key] = [cols[p].name for p in periods]
    status_col = spec.column(groups["status_group"][0])
    if not spec.codesets[status_col.codeset].groups:
        raise ConfigError(f"{spec.path.name}: the repayment-status codeset needs [groups]")
    settles = f.get("payment_settles", "previous_period")
    if settles not in ("previous_period", "same_period"):
        raise ConfigError(f"{spec.path.name}: payment_settles must be previous_period or same_period")
    cats = list(f.get("profile_categoricals", []))
    for c in cats:
        col = spec.column(c)
        if col.type != "code" or not spec.codesets[col.codeset].groups:
            raise ConfigError(f"{spec.path.name}: profile categorical '{c}' must be a code column with [groups]")
    return {
        "limit": f["credit_limit"], "status": groups["status_group"], "bill": groups["bill_group"],
        "paid": groups["paid_group"], "periods": periods, "profile_categoricals": cats,
        "threshold": int(f.get("cross_month_delay_threshold", 2)), "settles": settles,
        "age_bands": [int(a) for a in f.get("age_bands", [])],
    }


def _case_group(column: str, codeset) -> str:
    whens = " ".join(
        f"WHEN {_q(column)} IN ({', '.join(str(c) for c in codes)}) THEN '{name}'"
        for name, codes in codeset.groups.items())
    return f"CASE {whens} END"


def _q(identifier: str) -> str:
    """Quote an identifier. Names come from the validated specification (lower_snake_case)."""
    return '"' + identifier.replace('"', '""') + '"'


def object_names(spec: DatasetSpec, suffix: str = "") -> dict[str, str]:
    """Names of the feature objects. A suffix gives a separate set (robustness variants)."""
    k = spec.key + suffix
    return {"clean": f'clean.{_q(k)}', "monthly": f'clean.{_q(k + "_monthly")}',
            "features": f'features.{_q(k + "_client")}', "audit": f'features.{_q(k + "_audit")}'}


def build_sql(spec: DatasetSpec, suffix: str = "") -> list[tuple[str, str]]:
    """Return (label, statement) pairs in build order."""
    m = _mapping(spec)
    names = object_names(spec, suffix)
    raw = f'raw.{_q(spec.raw_table)}'
    idc, target = _q(spec.id_column), _q(spec.target_column)
    thr = m["threshold"]

    # 1. clean view -------------------------------------------------------------
    select = [idc]
    for col in spec.columns:
        if col.name == spec.id_column:
            continue
        cast = "::double precision" if col.type == "numeric" else ""
        select.append(f"{_q(col.name)}{cast} AS {_q(col.name)}")
        if col.type == "code" and col.role != "target":
            cs = spec.codesets[col.codeset]
            if cs.groups and col.role != "monthly":
                select.append(f"{_case_group(col.name, cs)} AS {_q(col.name + '_group')}")
            if cs.undocumented and col.role != "monthly":
                codes = ", ".join(str(c) for c in cs.undocumented)
                select.append(f"({_q(col.name)} IN ({codes}))::integer::smallint AS {_q(col.name + '_undocumented')}")
    clean_sql = f"CREATE VIEW {names['clean']} AS\nSELECT " + ",\n       ".join(select) + f"\nFROM {raw}"

    # 2. monthly long view: period_index 1 = latest month --------------------------
    rows = []
    for i, p in enumerate(spec.periods, start=1):
        rows.append(f"({i}, DATE '{p.month}-01', r.{_q(m['status'][i - 1])}, r.{_q(m['bill'][i - 1])}, "
                    f"r.{_q(m['paid'][i - 1])})")
    monthly_sql = (
        f"CREATE VIEW {names['monthly']} AS\n"
        f"SELECT r.{idc} AS entity_id, v.period_index, v.period_month, v.status, v.bill_amt, v.paid_amt\n"
        f"FROM {names['clean']} r\n"
        f"CROSS JOIN LATERAL (VALUES\n    " + ",\n    ".join(rows) +
        "\n) AS v(period_index, period_month, status, bill_amt, paid_amt)"
    )

    # 3. client feature materialised view ----------------------------------------
    n = len(m["periods"])
    status_cs = spec.codesets[spec.column(m["status"][0]).codeset]
    settled_bill = ("LEAD(bill_amt) OVER w" if m["settles"] == "previous_period" else "bill_amt")
    profile_cols = [f"c.{_q(m['limit'])} AS credit_limit"]
    for c in m["profile_categoricals"]:
        profile_cols.append(f"c.{_q(c + '_group')}")
        undoc = f"c.{_q(c + '_undocumented')}" if spec.codesets[spec.column(c).codeset].undocumented \
            else "0::smallint"
        profile_cols.append(f"{undoc} AS {_q(c + '_undocumented')}")
    features_sql = f"""CREATE MATERIALIZED VIEW {names['features']} AS
WITH monthly AS (
    SELECT mo.entity_id, mo.period_index, mo.status, mo.bill_amt, mo.paid_amt,
           GREATEST(mo.status, 0)                    AS delay,
           mo.bill_amt / NULLIF(c.{_q(m['limit'])}, 0) AS utilisation,
           {settled_bill}                            AS settled_bill
    FROM {names['monthly']} mo
    JOIN {names['clean']} c ON c.{idc} = mo.entity_id
    WINDOW w AS (PARTITION BY mo.entity_id ORDER BY mo.period_index)
),
per_month AS (
    SELECT *, CASE WHEN settled_bill > 0 THEN paid_amt / settled_bill END AS payment_ratio
    FROM monthly
),
agg AS (
    SELECT entity_id,
        MAX(delay) FILTER (WHERE period_index = 1)                        AS delay_months_latest,
        MAX(status) FILTER (WHERE period_index = 1)                       AS status_latest,
        MAX(delay) FILTER (WHERE period_index <= 3)                       AS max_delay_3m,
        MAX(delay)                                                        AS max_delay_6m,
        COUNT(*) FILTER (WHERE status >= {thr} AND period_index <= 3)     AS months_delay{thr}plus_3m,
        COUNT(*) FILTER (WHERE status >= {thr})                           AS months_delay{thr}plus_6m,
        MIN(period_index) FILTER (WHERE status >= {thr}) - 1              AS months_since_delay{thr}plus,
        COUNT(*) FILTER (WHERE status = -1)                               AS months_paid_duly_6m,
        COUNT(*) FILTER (WHERE status = -2)                               AS months_no_consumption_6m,
        COUNT(*) FILTER (WHERE status = 0)                                AS months_revolving_6m,
        MAX(utilisation) FILTER (WHERE period_index = 1)                  AS utilisation_latest,
        AVG(utilisation)                                                  AS utilisation_avg_6m,
        MAX(utilisation)                                                  AS utilisation_max_6m,
        REGR_SLOPE(utilisation, ({n + 1} - period_index)::double precision) AS utilisation_trend_6m,
        MAX(payment_ratio) FILTER (WHERE period_index = 1)                AS payment_ratio_latest,
        AVG(payment_ratio)                                                AS payment_ratio_avg,
        MIN(payment_ratio)                                                AS payment_ratio_min,
        COUNT(payment_ratio)                                              AS payment_ratio_months,
        SUM(paid_amt) / NULLIF(SUM(GREATEST(bill_amt, 0)), 0)             AS paid_to_billed_6m,
        SUM(paid_amt)                                                     AS paid_total_6m,
        (MAX(bill_amt) FILTER (WHERE period_index = 1)
           - MAX(bill_amt) FILTER (WHERE period_index = {n}))             AS bill_change_6m,
        COUNT(*) FILTER (WHERE bill_amt < 0)                              AS months_credit_balance_6m,
        COUNT(*) FILTER (WHERE bill_amt = 0 AND paid_amt = 0)             AS months_inactive_6m
    FROM per_month
    GROUP BY entity_id
)
SELECT c.{idc} AS entity_id,
       {(','+chr(10)+'       ').join(profile_cols)},
       {_case_group('status_latest', status_cs).replace(chr(34) + 'status_latest' + chr(34), 'a.status_latest')} AS status_latest_group,
       a.delay_months_latest::double precision, a.max_delay_3m::double precision, a.max_delay_6m::double precision,
       a.months_delay{thr}plus_3m::integer, a.months_delay{thr}plus_6m::integer,
       a.months_since_delay{thr}plus::double precision,
       a.months_paid_duly_6m::integer, a.months_no_consumption_6m::integer, a.months_revolving_6m::integer,
       a.utilisation_latest, a.utilisation_avg_6m, a.utilisation_max_6m, a.utilisation_trend_6m,
       a.bill_change_6m / NULLIF(c.{_q(m['limit'])}, 0) AS bill_change_6m_rel_limit,
       a.payment_ratio_latest, a.payment_ratio_avg, a.payment_ratio_min, a.payment_ratio_months::integer,
       a.paid_to_billed_6m,
       a.paid_total_6m / NULLIF(c.{_q(m['limit'])}, 0) AS paid_total_6m_rel_limit,
       a.months_credit_balance_6m::integer, a.months_inactive_6m::integer,
       (a.payment_ratio_months = 0)::integer::smallint AS payment_ratio_undefined
FROM {names['clean']} c
JOIN agg a ON a.entity_id = c.{idc}"""

    index_sql = (f"CREATE UNIQUE INDEX {_q(spec.key + suffix + '_client_entity_uq')} "
                 f"ON {names['features']} (entity_id)")

    # 4. audit view: sensitive attributes, never joined into model features --------
    sens = spec.by_role("sensitive")
    audit_cols = [f"c.{idc} AS entity_id"] + [f"c.{_q(s.name)}" for s in sens]
    age_col = next((s.name for s in sens if s.name == "age"), None)
    if age_col and m["age_bands"]:
        edges = m["age_bands"]
        whens = []
        for lo, hi in zip(edges, edges[1:]):
            whens.append(f"WHEN c.{_q(age_col)} < {hi} THEN '{lo}-{hi - 1}'")
        audit_cols.append(f"CASE WHEN c.{_q(age_col)} < {edges[0]} THEN 'under {edges[0]}' "
                          + " ".join(whens) + f" ELSE '{edges[-1]}+' END AS age_band")
    audit_sql = (f"CREATE VIEW {names['audit']} AS\nSELECT " + ", ".join(audit_cols)
                 + f"\nFROM {names['clean']} c")
    _ = target  # the default flag is deliberately not selected by any feature object
    return [("clean view", clean_sql), ("monthly view", monthly_sql), ("feature view", features_sql),
            ("feature index", index_sql), ("audit view", audit_sql)]


def drop_sql(spec: DatasetSpec, suffix: str = "") -> list[str]:
    names = object_names(spec, suffix)
    return [f"DROP VIEW IF EXISTS {names['audit']}",
            f"DROP MATERIALIZED VIEW IF EXISTS {names['features']}",
            f"DROP VIEW IF EXISTS {names['monthly']}",
            f"DROP VIEW IF EXISTS {names['clean']}"]


def sql_text(spec: DatasetSpec) -> str:
    parts = [f"-- {label}\n{stmt};" for label, stmt in build_sql(spec)]
    return "\n\n".join(parts) + "\n"


def sql_hash(spec: DatasetSpec) -> str:
    return hashlib.sha256(sql_text(spec).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------------
def create_feature_objects(conn: psycopg.Connection, spec: DatasetSpec, suffix: str = "") -> None:
    with conn.transaction():
        for stmt in drop_sql(spec, suffix):
            conn.execute(stmt)
        for _, stmt in build_sql(spec, suffix):
            conn.execute(stmt)
        conn.execute(f"ANALYZE {object_names(spec, suffix)['features']}")


def read_features(conn: psycopg.Connection, spec: DatasetSpec) -> pd.DataFrame:
    cur = conn.execute(f"SELECT * FROM {object_names(spec)['features']} ORDER BY entity_id")
    cols = [d.name for d in cur.description]
    return pd.DataFrame(cur.fetchall(), columns=cols)


def catalog_frame(spec: DatasetSpec, frame: pd.DataFrame) -> pd.DataFrame:
    """Label-free description of every feature (all rows; no learned parameter)."""
    rows = []
    for order, f in enumerate(feature_catalog(spec), start=1):
        s = frame[f.name]
        numeric = pd.to_numeric(s, errors="coerce") if f.kind != "category" else None
        rows.append({
            "order": order, "feature": f.name, "family": f.family, "kind": f.kind,
            "in_s0": "S0" in f.sets, "in_s1": "S1" in f.sets, "description": f.description,
            "missing_share": float(s.isna().mean()),
            "distinct": int(s.nunique(dropna=True)),
            "min": float(numeric.min()) if numeric is not None and numeric.notna().any() else None,
            "median": float(numeric.median()) if numeric is not None and numeric.notna().any() else None,
            "max": float(numeric.max()) if numeric is not None and numeric.notna().any() else None,
            "top_level": str(s.mode(dropna=True).iloc[0]) if f.kind == "category" and s.notna().any() else None,
        })
    return pd.DataFrame(rows)


def run_features(settings: Settings, db: DatabaseSettings, spec: DatasetSpec, *,
                 dbname: str | None = None) -> dict:
    base = settings.dataset_artefacts(spec.key)
    ingest = artefacts.read_manifest(base).get("stages", {}).get("ingest")
    if not ingest or ingest.get("status") != "succeeded":
        raise ArtefactMissingError("No successful ingestion. Run: python -m cri ingest")
    catalog = feature_catalog(spec)
    with connect(db, dbname) as conn:
        apply_migrations(conn, settings.migrations_dir)
        latest = conn.execute(
            "SELECT run_id::text FROM meta.ingest_runs WHERE dataset_key = %s AND status = 'succeeded' "
            "ORDER BY started_at DESC LIMIT 1", (spec.key,)).fetchone()
        if latest is None or latest[0] != ingest["run_id"]:
            raise DataValidationError("Database and artefacts refer to different ingestion runs. "
                                      "Re-run: python -m cri ingest")
        create_feature_objects(conn, spec)
        frame = read_features(conn, spec)
        raw_rows = conn.execute(sql.SQL("SELECT count(*) FROM {}").format(
            sql.Identifier("raw", spec.raw_table))).fetchone()[0]
        expected_cols = ["entity_id"] + [f.name for f in catalog]
        if list(frame.columns) != expected_cols:
            raise DataValidationError(f"Feature view columns {list(frame.columns)} differ from the catalogue")
        if len(frame) != raw_rows or not frame["entity_id"].is_unique:
            raise DataValidationError(f"Feature view has {len(frame)} rows; raw table has {raw_rows}")
        build_id = str(uuid.uuid4())
        digest = sql_hash(spec)
        with conn.transaction():
            conn.execute(
                "INSERT INTO meta.feature_builds (build_id, dataset_key, ingest_run_id, sql_sha256, feature_rows, "
                "feature_columns) VALUES (%s, %s, %s, %s, %s, %s)",
                (build_id, spec.key, ingest["run_id"], digest, len(frame), json.dumps(expected_cols)))

    cat = catalog_frame(spec, frame)
    artefacts.write_frame(base, "features/feature_catalog.parquet", cat)
    (base / "features").mkdir(parents=True, exist_ok=True)
    (base / "features" / "feature_views.sql").write_text(sql_text(spec), encoding="utf-8")
    artefacts.invalidate_after(base, "features")
    artefacts.update_manifest(base, "features", {
        "build_id": build_id, "sql_sha256": digest, "ingest_run_id": ingest["run_id"], "rows": len(frame),
        "s0": [f.name for f in catalog if "S0" in f.sets], "s1": [f.name for f in catalog if "S1" in f.sets],
        "source_kind": ingest.get("source_kind"),
    })
    log.info("Features built", extra={"ctx": {"build_id": build_id, "rows": len(frame), "sql_sha256": digest}})
    return {"build_id": build_id, "rows": len(frame), "sql_sha256": digest, "catalog": cat}


EDA_FILES = ["eda/segment_rates.parquet", "eda/portfolio_kpis.parquet"]
