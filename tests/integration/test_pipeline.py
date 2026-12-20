"""Ingestion and split against a real PostgreSQL 18 database."""

import hashlib

import pandas as pd
import pytest

from p2plus import artefacts
from p2plus.db import connect
from p2plus.errors import DataValidationError, SourceFileError
from p2plus.ingest import DQ_FILES, run_ingest
from p2plus.split import run_split
from p2plus.synthetic import write_source_csv

N = 2_000


@pytest.fixture
def source(spec, settings):
    return write_source_csv(spec, settings.data_dir / "synthetic.csv", n_rows=N, seed=11)


def test_ingest_loads_reconciles_and_logs(spec, settings, db_settings, test_db, source):
    result = run_ingest(settings, db_settings, spec, source, "synthetic", dbname=test_db)
    assert result.status == "succeeded" and result.rows == N

    with connect(db_settings, test_db) as conn:
        assert conn.execute('SELECT count(*) FROM raw.uci_credit_card').fetchone()[0] == N
        types = dict(conn.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = 'raw' AND table_name = 'uci_credit_card'").fetchall())
        run = conn.execute("SELECT status, source_rows, loaded_rows, source_kind FROM meta.ingest_runs "
                           "WHERE run_id = %s", (result.run_id,)).fetchone()
        logged = conn.execute("SELECT count(*) FROM meta.data_quality_log WHERE run_id = %s",
                              (result.run_id,)).fetchone()[0]
        mapped = conn.execute("SELECT count(*) FROM meta.column_mapping WHERE dataset_key = %s",
                              (spec.key,)).fetchone()[0]
        pk = conn.execute("SELECT count(*) FROM information_schema.table_constraints WHERE table_schema = 'raw' "
                          "AND table_name = 'uci_credit_card' AND constraint_type = 'PRIMARY KEY'").fetchone()[0]
    expected = {"integer": "integer", "numeric": "numeric", "code": "smallint"}
    assert types == {c.name: expected[c.type] for c in spec.columns}
    assert run == ("succeeded", N, N, "synthetic")
    assert logged == len(result.findings) and mapped == len(spec.columns) and pk == 1

    base = settings.dataset_artefacts(spec.key)
    recon = artefacts.read_frame(base, DQ_FILES["reconciliation"])
    assert recon["matches"].all() and len(recon) == 1 + 2 * len(spec.columns)
    for rel in DQ_FILES.values():
        assert (base / rel).is_file()
    manifest = artefacts.read_manifest(base)["stages"]["ingest"]
    assert manifest["status"] == "succeeded" and manifest["source_kind"] == "synthetic"


def test_blocking_errors_load_nothing_but_are_recorded(spec, settings, db_settings, test_db, source):
    lines = source.read_text(encoding="utf-8").splitlines()
    cells = lines[2].split(",")
    cells[6] = "-7"                                   # PAY_0: a code in neither list
    lines[2] = ",".join(cells)
    source.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(DataValidationError, match="codes.unknown"):
        run_ingest(settings, db_settings, spec, source, "synthetic", dbname=test_db)
    with connect(db_settings, test_db) as conn:
        assert conn.execute("SELECT to_regclass('raw.uci_credit_card')").fetchone()[0] is None
        assert conn.execute("SELECT status FROM meta.ingest_runs").fetchone()[0] == "failed"
    base = settings.dataset_artefacts(spec.key)
    findings = artefacts.read_frame(base, DQ_FILES["findings"])
    assert (findings["severity"] == "error").sum() == 1
    assert not (base / DQ_FILES["reconciliation"]).exists()
    assert artefacts.read_manifest(base)["stages"]["ingest"]["status"] == "failed"


def test_real_file_must_match_recorded_hash(spec, settings, db_settings, test_db, source):
    import dataclasses

    pinned = dataclasses.replace(spec, meta={**spec.meta, "sha256": "0" * 64})
    with pytest.raises(SourceFileError, match="not the verified source file"):
        run_ingest(settings, db_settings, pinned, source, "real", dbname=test_db)


def test_split_is_stored_hashed_and_invalidated_by_reingest(spec, settings, db_settings, test_db, source):
    run_ingest(settings, db_settings, spec, source, "synthetic", dbname=test_db)
    result = run_split(settings, db_settings, spec, dbname=test_db)
    base = settings.dataset_artefacts(spec.key)
    csv_bytes = (base / "split" / "split_assignment.csv").read_bytes()
    assert hashlib.sha256(csv_bytes).hexdigest() == result.sha256
    with connect(db_settings, test_db) as conn:
        stored = conn.execute("SELECT assignment_sha256, entity_rows FROM meta.split_runs WHERE split_id = %s",
                              (result.split_id,)).fetchone()
        parts = dict(conn.execute("SELECT partition, count(*) FROM meta.split_assignment WHERE split_id = %s "
                                  "GROUP BY partition", (result.split_id,)).fetchall())
        db_rows = conn.execute("SELECT entity_id, partition, cv_fold FROM meta.split_assignment "
                               "WHERE split_id = %s ORDER BY entity_id", (result.split_id,)).fetchall()
    assert stored == (result.sha256, N)
    assert parts == {"train": 1200, "calibration": 200, "threshold": 200, "test": 400}
    from_db = pd.DataFrame(db_rows, columns=["entity_id", "partition", "cv_fold"])
    from_db["cv_fold"] = from_db["cv_fold"].astype("Int64")
    assert from_db.equals(result.assignment.reset_index(drop=True))

    # A new load makes the old split stale: its outputs are removed.
    run_ingest(settings, db_settings, spec, source, "synthetic", dbname=test_db)
    assert "split" not in artefacts.read_manifest(base)["stages"]
    assert not (base / "split" / "split_assignment.csv").exists()
