"""Ingestion: source file -> validated, typed PostgreSQL table + data-quality artefacts.

Steps (each one logged):
1. Read the file and count its rows independently of the reader.
2. Convert types and run every validation rule from the dataset specification.
3. Write the data-quality artefacts (always, so a failed run is visible on the
   Data Quality page with the reason).
4. If no rule failed: in one transaction, recreate raw.<dataset>, COPY the rows in,
   and reconcile row counts and column sums between pandas and PostgreSQL. Any
   mismatch rolls the whole load back.
5. Record the run, the column mapping and every finding in the meta schema.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import psycopg
from psycopg import sql

from cri import __version__, artefacts
from cri.db import apply_migrations, connect
from cri.errors import DataValidationError, SourceFileError
from cri.logging_setup import get_logger
from cri.profiling import code_values, column_profile
from cri.settings import DatabaseSettings, Settings
from cri.source import read_source
from cri.spec import DatasetSpec
from cri.validation import (
    Finding,
    coerce_types,
    extra_column_findings,
    findings_frame,
    has_errors,
    validate,
)

log = get_logger("ingest")

DQ_FILES = {
    "findings": "dq/findings.parquet",
    "profile": "dq/column_profile.parquet",
    "codes": "dq/code_values.parquet",
    "reconciliation": "dq/load_reconciliation.parquet",
}
SPLIT_FILES = ["split/partition_summary.parquet", "split/fold_summary.parquet", "split/split_assignment.csv"]


@dataclass(frozen=True)
class IngestResult:
    run_id: str
    status: str
    rows: int
    findings: list[Finding]


def _create_table_sql(spec: DatasetSpec) -> sql.Composed:
    columns = []
    for col in spec.columns:
        null = sql.SQL("") if col.nullable else sql.SQL(" NOT NULL")
        columns.append(sql.SQL("{} {}{}").format(sql.Identifier(col.name), sql.SQL(col.sql_type), null))
    columns.append(sql.SQL("PRIMARY KEY ({})").format(sql.Identifier(spec.id_column)))
    return sql.SQL("CREATE TABLE {} ({})").format(
        sql.Identifier("raw", spec.raw_table), sql.SQL(", ").join(columns)
    )


def _python_value(value):
    if value is None or value is pd.NA:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    return value.item() if hasattr(value, "item") else value


def _load_and_reconcile(conn: psycopg.Connection, spec: DatasetSpec, frame: pd.DataFrame, run_id: str) -> pd.DataFrame:
    """Recreate the raw table and load it. Runs inside the caller's transaction."""
    table = sql.Identifier("raw", spec.raw_table)
    names = [c.name for c in spec.columns]
    # CASCADE also drops the clean and feature views built on the old table; they are stale.
    conn.execute(sql.SQL("DROP TABLE IF EXISTS {} CASCADE").format(table))
    conn.execute(_create_table_sql(spec))
    conn.execute(sql.SQL("COMMENT ON TABLE {} IS {}").format(
        table, sql.Literal(f"{spec.name}. Loaded by ingest run {run_id}. Values as delivered.")))
    for col in spec.columns:
        conn.execute(sql.SQL("COMMENT ON COLUMN {} IS {}").format(
            sql.Identifier("raw", spec.raw_table, col.name),
            sql.Literal(f"Source column '{col.source}'. {col.description}".strip())))

    copy_sql = sql.SQL("COPY {} ({}) FROM STDIN").format(table, sql.SQL(", ").join(map(sql.Identifier, names)))
    with conn.cursor() as cur:
        with cur.copy(copy_sql) as copy:
            for row in frame[names].itertuples(index=False, name=None):
                copy.write_row([_python_value(v) for v in row])
    conn.execute(sql.SQL("ANALYZE {}").format(table))

    # Reconcile: row count and every column's sum and non-null count.
    selects = [sql.SQL("count(*)")]
    for name in names:
        selects += [sql.SQL("count({})").format(sql.Identifier(name)),
                    sql.SQL("sum({})::text").format(sql.Identifier(name))]
    db_row = conn.execute(sql.SQL("SELECT {} FROM {}").format(sql.SQL(", ").join(selects), table)).fetchone()
    records = [{"item": "rows", "source": float(len(frame)), "database": float(db_row[0])}]
    for i, name in enumerate(names):
        db_count, db_sum = db_row[1 + 2 * i], db_row[2 + 2 * i]
        records.append({"item": f"{name}: non-null count", "source": float(frame[name].notna().sum()),
                        "database": float(db_count)})
        records.append({"item": f"{name}: sum", "source": float(frame[name].sum(skipna=True)),
                        "database": float(db_sum) if db_sum is not None else 0.0})
    rec = pd.DataFrame(records)
    rec["matches"] = [math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-9) for a, b in zip(rec["source"], rec["database"])]
    return rec


def _write_dq_artefacts(base: Path, findings: list[Finding], typed: pd.DataFrame | None, spec: DatasetSpec,
                        reconciliation: pd.DataFrame | None) -> None:
    artefacts.write_frame(base, DQ_FILES["findings"], findings_frame(findings))
    if typed is not None:
        artefacts.write_frame(base, DQ_FILES["profile"], column_profile(typed, spec))
        artefacts.write_frame(base, DQ_FILES["codes"], code_values(typed, spec))
    if reconciliation is not None:
        artefacts.write_frame(base, DQ_FILES["reconciliation"], reconciliation)
    else:
        (base / DQ_FILES["reconciliation"]).unlink(missing_ok=True)


def _record_run(conn: psycopg.Connection, run: dict, spec: DatasetSpec, findings: list[Finding]) -> None:
    with conn.transaction():
        conn.execute(
            """
            INSERT INTO meta.ingest_runs (run_id, dataset_key, source_kind, source_file, source_sha256,
                spec_sha256, source_rows, loaded_rows, status, app_version, finished_at, message)
            VALUES (%(run_id)s, %(dataset_key)s, %(source_kind)s, %(source_file)s, %(source_sha256)s,
                %(spec_sha256)s, %(source_rows)s, %(loaded_rows)s, %(status)s, %(app_version)s, now(), %(message)s)
            """,
            run,
        )
        conn.execute("DELETE FROM meta.column_mapping WHERE dataset_key = %s", (spec.key,))
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO meta.column_mapping (dataset_key, ordinal, source_column, canonical_name,
                       column_type, role, description) VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                [(spec.key, i, c.source, c.name, c.type, c.role, c.description)
                 for i, c in enumerate(spec.columns, start=1)],
            )
            cur.executemany(
                """INSERT INTO meta.data_quality_log (run_id, dataset_key, check_id, title, severity,
                       column_name, affected_rows, share, detail, treatment, reason)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                [(run["run_id"], spec.key, f.check_id, f.title, f.severity, f.column, int(f.affected_rows),
                  float(f.share), f.detail, f.treatment, f.reason) for f in findings],
            )


def run_ingest(settings: Settings, db: DatabaseSettings, spec: DatasetSpec, path: Path,
               source_kind: str, *, dbname: str | None = None) -> IngestResult:
    if source_kind not in ("real", "synthetic"):
        raise ValueError("source_kind must be 'real' or 'synthetic'")
    run_id = str(uuid.uuid4())
    base = settings.dataset_artefacts(spec.key)
    ctx = {"run_id": run_id, "dataset": spec.key, "source_kind": source_kind}
    log.info("Ingestion started", extra={"ctx": {**ctx, "file": str(path)}})

    source = read_source(path, spec)
    if source_kind == "real" and spec.source_sha256 and source.sha256 != spec.source_sha256:
        raise SourceFileError(
            f"{path.name} has SHA-256 {source.sha256}, but the specification expects {spec.source_sha256}. "
            "This is not the verified source file."
        )

    typed, findings = coerce_types(source.frame, spec)
    findings = extra_column_findings(source.extra_columns) + findings
    if not has_errors(findings):
        findings += validate(typed, spec, source_rows=source.physical_rows)

    run = {
        "run_id": run_id, "dataset_key": spec.key, "source_kind": source_kind, "source_file": path.name,
        "source_sha256": source.sha256, "spec_sha256": spec.sha256_of_spec, "source_rows": source.physical_rows,
        "loaded_rows": None, "status": "failed", "app_version": __version__, "message": None,
    }
    reconciliation = None
    with connect(db, dbname) as conn:
        apply_migrations(conn, settings.migrations_dir)
        if has_errors(findings):
            run["message"] = "Blocking validation errors; nothing loaded"
        else:
            try:
                with conn.transaction():
                    reconciliation = _load_and_reconcile(conn, spec, typed, run_id)
                    if not reconciliation["matches"].all():
                        bad = reconciliation.loc[~reconciliation["matches"], "item"].tolist()
                        raise DataValidationError(f"Database reconciliation failed for: {bad}")
            except DataValidationError as exc:
                findings.append(Finding("load.reconcile", "Database totals differ from the source", "error",
                                        detail=str(exc), reason="Load rolled back"))
                run["message"] = str(exc)
            else:
                findings.append(Finding(
                    "load.reconcile", "Database row count and column sums equal the source", "pass",
                    detail=f"{len(typed):,} rows; {len(reconciliation) - 1} column totals compared"))
                run["loaded_rows"] = len(typed)
                run["status"] = "succeeded"
        _record_run(conn, run, spec, findings)

    _write_dq_artefacts(base, findings, typed if not any(
        f.check_id.startswith("type") and f.severity == "error" for f in findings) else None, spec, reconciliation)
    severity_counts = findings_frame(findings)["severity"].value_counts().to_dict()
    artefacts.update_manifest(base, "ingest", {
        "run_id": run_id, "status": run["status"], "source_kind": source_kind, "source_file": path.name,
        "source_sha256": source.sha256, "spec_sha256": spec.sha256_of_spec, "rows": len(typed),
        "loaded_rows": run["loaded_rows"], "dataset_name": spec.name, "severity_counts": severity_counts,
    })
    if run["status"] == "succeeded":
        # Everything downstream belongs to the previous load and is now stale.
        from cri.features import EDA_FILES, FEATURE_FILES

        artefacts.remove_stage_outputs(base, "split", SPLIT_FILES)
        artefacts.remove_stage_outputs(base, "features", FEATURE_FILES)
        artefacts.remove_stage_outputs(base, "eda", EDA_FILES)
        log.info("Ingestion succeeded", extra={"ctx": {**ctx, "rows": len(typed)}})
        return IngestResult(run_id, "succeeded", len(typed), findings)

    errors = [f for f in findings if f.severity == "error"]
    log.error("Ingestion failed", extra={"ctx": {**ctx, "errors": len(errors)}})
    raise DataValidationError(
        "Ingestion failed with blocking findings:\n" + "\n".join(
            f"  - [{f.check_id}] {f.column or '(table)'}: {f.title}. {f.detail}" for f in errors),
        findings,
    )
