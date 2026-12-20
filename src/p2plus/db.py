"""PostgreSQL access and schema migrations.

Migrations are plain numbered SQL files in migrations/. Each file runs once, inside a
transaction, and its SHA-256 is recorded in meta.schema_migrations. Editing a file
that has already been applied is refused: schema changes go in a new file.
"""

from __future__ import annotations

import hashlib
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import psycopg
from psycopg import sql

from p2plus.errors import DatabaseError
from p2plus.logging_setup import get_logger
from p2plus.settings import DatabaseSettings

log = get_logger("db")
_MIGRATION_RE = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")


@contextmanager
def connect(db: DatabaseSettings, dbname: str | None = None, *, autocommit: bool = True) -> Iterator[psycopg.Connection]:
    """Open a connection. Autocommit is on by default: every write happens inside an
    explicit `with conn.transaction():` block, so what commits together is visible in
    the code rather than implied by the driver."""
    try:
        conn = psycopg.connect(db.conninfo(dbname), autocommit=autocommit)
    except psycopg.OperationalError as exc:
        raise DatabaseError(
            f"Cannot connect to PostgreSQL at {db.host}:{db.port} (database '{dbname or db.name}'). "
            f"Is the container running? Try: docker compose up -d   Details: {str(exc).strip()}"
        ) from exc
    try:
        yield conn
    finally:
        conn.close()


def server_version(conn: psycopg.Connection) -> int:
    return int(conn.execute("SHOW server_version_num").fetchone()[0])


def require_postgres_18(conn: psycopg.Connection) -> None:
    version = server_version(conn)
    if version < 180000:
        raise DatabaseError(f"PostgreSQL 18 is required; the server reports version number {version}.")


def discover_migrations(directory: Path) -> list[tuple[str, Path]]:
    files = []
    for path in sorted(directory.glob("*.sql")):
        match = _MIGRATION_RE.match(path.name)
        if not match:
            raise DatabaseError(f"Migration file name must look like 0001_description.sql: {path.name}")
        files.append((match.group(1), path))
    versions = [v for v, _ in files]
    if len(versions) != len(set(versions)):
        raise DatabaseError("Two migration files share a version number")
    return files


def apply_migrations(conn: psycopg.Connection, directory: Path) -> list[str]:
    """Apply pending migrations in order. Returns the file names applied."""
    require_postgres_18(conn)
    with conn.transaction():
        conn.execute("CREATE SCHEMA IF NOT EXISTS meta")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS meta.schema_migrations (
                version    text PRIMARY KEY,
                filename   text NOT NULL,
                sha256     char(64) NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
            """
        )
    applied = {row[0]: (row[1], row[2]) for row in conn.execute(
        "SELECT version, filename, sha256 FROM meta.schema_migrations")}
    done: list[str] = []
    for version, path in discover_migrations(directory):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if version in applied:
            if applied[version][1] != digest:
                raise DatabaseError(
                    f"Migration {path.name} was changed after it was applied. "
                    "Put schema changes in a new migration file instead."
                )
            continue
        log.info("Applying migration", extra={"ctx": {"file": path.name}})
        try:
            with conn.transaction():
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute(
                    "INSERT INTO meta.schema_migrations (version, filename, sha256) VALUES (%s, %s, %s)",
                    (version, path.name, digest),
                )
        except psycopg.Error as exc:
            raise DatabaseError(f"Migration {path.name} failed: {str(exc).strip()}") from exc
        done.append(path.name)
    return done


def ident(*parts: str) -> sql.Identifier:
    return sql.Identifier(*parts)
