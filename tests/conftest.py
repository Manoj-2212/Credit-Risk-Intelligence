"""Shared fixtures. Database tests run against a throwaway database on the PostgreSQL 18
server configured in .env and are skipped when that server is unreachable."""

from __future__ import annotations

import dataclasses
import os
import uuid
from pathlib import Path

import pytest

from p2plus.settings import load_database_settings, load_settings
from p2plus.spec import load_spec

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def spec():
    return load_spec(REPO / "datasets" / "uci_credit_card.toml")


@pytest.fixture
def settings(tmp_path):
    base = load_settings(REPO)
    return dataclasses.replace(base, data_dir=tmp_path / "data", artefacts_dir=tmp_path / "artefacts",
                               logs_dir=tmp_path / "logs")


@pytest.fixture(scope="session")
def db_settings():
    try:
        db = load_database_settings(REPO)
    except Exception as exc:  # no .env / credentials
        pytest.skip(f"database not configured: {exc}")
    import psycopg

    try:
        with psycopg.connect(db.conninfo("postgres"), autocommit=True) as conn:
            conn.execute("SELECT 1")
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL not reachable: {str(exc).strip()[:120]}")
    return db


@pytest.fixture
def test_db(db_settings):
    """Create an empty database for one test and drop it afterwards."""
    import psycopg
    from psycopg import sql

    name = f"p2plus_test_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(db_settings.conninfo("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        yield name
    finally:
        with psycopg.connect(db_settings.conninfo("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


def pytest_collection_modifyitems(config, items):
    for item in items:
        if "integration" in str(item.fspath):
            item.add_marker(pytest.mark.db)
