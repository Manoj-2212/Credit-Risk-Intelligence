import shutil

import pytest

from p2plus.db import apply_migrations, connect, server_version
from p2plus.errors import DatabaseError


def test_server_is_postgresql_18(db_settings, test_db):
    with connect(db_settings, test_db) as conn:
        assert server_version(conn) >= 180000


def test_migrations_apply_once(db_settings, test_db, settings):
    with connect(db_settings, test_db) as conn:
        first = apply_migrations(conn, settings.migrations_dir)
        second = apply_migrations(conn, settings.migrations_dir)
        schemas = {r[0] for r in conn.execute("SELECT schema_name FROM information_schema.schemata")}
        recorded = conn.execute("SELECT count(*) FROM meta.schema_migrations").fetchone()[0]
    assert first and second == []
    assert {"raw", "clean", "features", "meta"} <= schemas
    assert recorded == len(first)


def test_edited_migration_is_refused(db_settings, test_db, settings, tmp_path):
    copy = tmp_path / "migrations"
    shutil.copytree(settings.migrations_dir, copy)
    with connect(db_settings, test_db) as conn:
        apply_migrations(conn, copy)
        target = sorted(copy.glob("*.sql"))[0]
        target.write_text(target.read_text() + "\n-- edited\n")
        with pytest.raises(DatabaseError, match="changed after it was applied"):
            apply_migrations(conn, copy)


def test_failed_migration_rolls_back(db_settings, test_db, settings, tmp_path):
    copy = tmp_path / "migrations"
    shutil.copytree(settings.migrations_dir, copy)
    (copy / "9999_broken.sql").write_text("CREATE TABLE meta.half_done (x int);\nSELECT * FROM no_such_table;\n")
    with connect(db_settings, test_db) as conn:
        with pytest.raises(DatabaseError, match="9999_broken.sql failed"):
            apply_migrations(conn, copy)
        exists = conn.execute("SELECT to_regclass('meta.half_done')").fetchone()[0]
        recorded = conn.execute("SELECT count(*) FROM meta.schema_migrations WHERE version = '9999'").fetchone()[0]
    assert exists is None and recorded == 0
