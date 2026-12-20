"""Central configuration.

Two sources, kept apart on purpose:
* config/app.toml holds non-secret settings and is committed to git.
* Environment variables (optionally from a local .env file that git ignores) hold
  database credentials and can override the active dataset and paths.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from p2plus.errors import ConfigError

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def project_root() -> Path:
    """Root of the project. P2PLUS_ROOT overrides it (used by tests)."""
    override = os.environ.get("P2PLUS_ROOT")
    return Path(override).resolve() if override else PROJECT_ROOT


def load_dotenv(path: Path) -> dict[str, str]:
    """Read KEY=VALUE lines from a .env file without overriding real environment
    variables. Deliberately tiny: no interpolation, optional surrounding quotes."""
    loaded: dict[str, str] = {}
    if not path.is_file():
        return loaded
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ConfigError(f"{path.name} line {number}: expected KEY=VALUE")
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        loaded[key] = value
        os.environ.setdefault(key, value)
    return loaded


@dataclass(frozen=True)
class DatabaseSettings:
    host: str
    port: int
    name: str
    user: str
    password: str = field(repr=False)

    def conninfo(self, dbname: str | None = None) -> str:
        """libpq keyword/value string. Values are quoted so spaces or quotes in a
        password cannot break the string."""

        def quote(value: str) -> str:
            return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"

        parts = {
            "host": self.host,
            "port": str(self.port),
            "dbname": dbname or self.name,
            "user": self.user,
            "password": self.password,
            "application_name": "p2plus",
            "connect_timeout": "5",
        }
        return " ".join(f"{k}={quote(v)}" for k, v in parts.items())


@dataclass(frozen=True)
class SplitSettings:
    seed: int
    test_share: float
    calibration_share: float
    threshold_share: float
    cv_folds: int

    @property
    def train_share(self) -> float:
        return 1.0 - self.test_share - self.calibration_share - self.threshold_share


@dataclass(frozen=True)
class Settings:
    root: Path
    active_dataset: str
    datasets_dir: Path
    data_dir: Path
    artefacts_dir: Path
    logs_dir: Path
    migrations_dir: Path
    log_level: str
    split: SplitSettings

    def dataset_spec_path(self, key: str | None = None) -> Path:
        return self.datasets_dir / f"{key or self.active_dataset}.toml"

    def dataset_artefacts(self, key: str | None = None) -> Path:
        return self.artefacts_dir / (key or self.active_dataset)


def _require(env: str) -> str:
    value = os.environ.get(env, "").strip()
    if not value:
        raise ConfigError(
            f"Environment variable {env} is not set. Copy .env.example to .env and fill it in."
        )
    return value


def load_settings(root: Path | None = None) -> Settings:
    root = (root or project_root()).resolve()
    load_dotenv(root / ".env")
    config_path = root / "config" / "app.toml"
    if not config_path.is_file():
        raise ConfigError(f"Missing configuration file: {config_path}")
    try:
        cfg = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{config_path} is not valid TOML: {exc}") from exc

    try:
        paths = cfg["paths"]
        split = cfg["split"]

        def path_setting(key: str, env: str) -> Path:
            value = os.environ.get(env) or paths[key]
            p = Path(value)
            return p if p.is_absolute() else root / p

        split_settings = SplitSettings(
            seed=int(split["seed"]),
            test_share=float(split["test_share"]),
            calibration_share=float(split["calibration_share"]),
            threshold_share=float(split["threshold_share"]),
            cv_folds=int(split["cv_folds"]),
        )
        settings = Settings(
            root=root,
            active_dataset=os.environ.get("P2PLUS_DATASET") or cfg["project"]["active_dataset"],
            datasets_dir=path_setting("datasets_dir", "P2PLUS_DATASETS_DIR"),
            data_dir=path_setting("data_dir", "P2PLUS_DATA_DIR"),
            artefacts_dir=path_setting("artefacts_dir", "P2PLUS_ARTEFACTS_DIR"),
            logs_dir=path_setting("logs_dir", "P2PLUS_LOGS_DIR"),
            migrations_dir=path_setting("migrations_dir", "P2PLUS_MIGRATIONS_DIR"),
            log_level=os.environ.get("P2PLUS_LOG_LEVEL") or cfg["logging"]["level"],
            split=split_settings,
        )
    except (KeyError, ValueError, TypeError) as exc:
        raise ConfigError(f"Invalid or incomplete {config_path.name}: {exc}") from exc

    shares = [split_settings.test_share, split_settings.calibration_share, split_settings.threshold_share]
    if any(s <= 0 for s in shares) or split_settings.train_share <= 0:
        raise ConfigError("Split shares must be positive and leave a positive Train share")
    if split_settings.cv_folds < 2:
        raise ConfigError("cv_folds must be at least 2")
    return settings


def load_database_settings(root: Path | None = None) -> DatabaseSettings:
    load_dotenv((root or project_root()) / ".env")
    try:
        port = int(os.environ.get("POSTGRES_PORT", "5433"))
    except ValueError as exc:
        raise ConfigError("POSTGRES_PORT must be a number") from exc
    return DatabaseSettings(
        host=os.environ.get("POSTGRES_HOST", "localhost"),
        port=port,
        name=_require("POSTGRES_DB"),
        user=_require("POSTGRES_USER"),
        password=_require("POSTGRES_PASSWORD"),
    )
