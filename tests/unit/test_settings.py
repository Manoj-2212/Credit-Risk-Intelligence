import os

import pytest

from p2plus.errors import ConfigError
from p2plus.settings import DatabaseSettings, load_database_settings, load_dotenv, load_settings


def test_dotenv_parsing_does_not_override_real_environment(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text('# comment\nP2T_A=plain\nP2T_B="quoted value"\nP2T_C=kept\n\n', encoding="utf-8")
    monkeypatch.delenv("P2T_A", raising=False)
    monkeypatch.delenv("P2T_B", raising=False)
    monkeypatch.setenv("P2T_C", "from-environment")
    loaded = load_dotenv(env)
    assert loaded == {"P2T_A": "plain", "P2T_B": "quoted value", "P2T_C": "kept"}
    assert os.environ["P2T_A"] == "plain" and os.environ["P2T_B"] == "quoted value"
    assert os.environ["P2T_C"] == "from-environment"


def test_dotenv_rejects_malformed_line(tmp_path):
    env = tmp_path / ".env"
    env.write_text("NOT_A_PAIR\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="line 1"):
        load_dotenv(env)


def test_missing_password_is_a_clear_error(tmp_path, monkeypatch):
    for key in ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("POSTGRES_DB", "x")
    monkeypatch.setenv("POSTGRES_USER", "y")
    with pytest.raises(ConfigError, match="POSTGRES_PASSWORD"):
        load_database_settings(tmp_path)


def test_conninfo_quotes_awkward_passwords():
    db = DatabaseSettings("localhost", 5433, "p2plus", "u", "pa ss'word\\x")
    info = db.conninfo()
    assert "password='pa ss\\'word\\\\x'" in info
    assert "pa ss" not in repr(db)          # password hidden from repr


def test_split_settings_loaded(tmp_path):
    settings = load_settings()
    assert settings.split.seed == 42
    assert settings.split.train_share == pytest.approx(0.60)
