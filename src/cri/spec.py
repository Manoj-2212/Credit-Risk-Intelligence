"""Dataset specification: the declarative description of a source dataset.

A specification maps source columns to canonical names and gives each column a type,
a role and validation rules. Everything downstream (ingestion, validation, profiling,
the dashboard) works from the specification, so no module hardcodes a dataset.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from cri.errors import ConfigError

COLUMN_TYPES = {"integer", "numeric", "code"}
ROLES = {"id", "target", "profile", "sensitive", "monthly"}
TREATMENTS = {"keep_and_flag", "reject"}
SQL_TYPES = {"integer": "integer", "numeric": "numeric", "code": "smallint"}
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


@dataclass(frozen=True)
class CodeSet:
    name: str
    treatment: str
    documented: dict[int, str]
    undocumented: dict[int, str]
    groups: dict[str, tuple[int, ...]] = field(default_factory=dict)

    def group_of(self, code: int) -> str | None:
        for name, codes in self.groups.items():
            if code in codes:
                return name
        return None

    @property
    def all_codes(self) -> dict[int, str]:
        return {**self.documented, **self.undocumented}

    def label(self, code: int) -> str:
        return self.all_codes.get(code, f"Unknown code {code}")


@dataclass(frozen=True)
class Period:
    key: str
    month: str


@dataclass(frozen=True)
class ColumnSpec:
    source: str
    name: str
    type: str
    role: str
    description: str = ""
    codeset: str | None = None
    unique: bool = False
    nullable: bool = False
    min: float | None = None
    max: float | None = None
    unit: str | None = None
    group: str | None = None
    period: str | None = None

    @property
    def sql_type(self) -> str:
        return SQL_TYPES[self.type]


@dataclass(frozen=True)
class DatasetSpec:
    key: str
    name: str
    path: Path
    sha256_of_spec: str
    meta: dict
    id_column: str
    target_column: str
    positive_label: int
    columns: tuple[ColumnSpec, ...]
    codesets: dict[str, CodeSet]
    periods: tuple[Period, ...] = field(default_factory=tuple)
    features: dict = field(default_factory=dict)

    # --- convenience -----------------------------------------------------------
    @property
    def header_row(self) -> int:
        return int(self.meta.get("header_row", 0))

    @property
    def expected_rows(self) -> int | None:
        value = self.meta.get("expected_rows")
        return int(value) if value is not None else None

    @property
    def source_sha256(self) -> str:
        return str(self.meta.get("sha256", "")).strip().lower()

    @property
    def raw_table(self) -> str:
        return self.key

    def column(self, name: str) -> ColumnSpec:
        for col in self.columns:
            if col.name == name:
                return col
        raise KeyError(name)

    def by_role(self, *roles: str) -> list[ColumnSpec]:
        return [c for c in self.columns if c.role in roles]

    def source_to_name(self) -> dict[str, str]:
        return {c.source: c.name for c in self.columns}

    def period_month(self, key: str | None) -> str | None:
        for p in self.periods:
            if p.key == key:
                return p.month
        return None


def _parse_codes(name: str, raw: dict, where: str) -> dict[int, str]:
    codes: dict[int, str] = {}
    for key, label in (raw or {}).items():
        try:
            codes[int(key)] = str(label)
        except ValueError as exc:
            raise ConfigError(f"{where}: code '{key}' in codeset '{name}' is not an integer") from exc
    return codes


def load_spec(path: Path) -> DatasetSpec:
    """Load and structurally validate a dataset specification."""
    if not path.is_file():
        raise ConfigError(f"Dataset specification not found: {path}")
    raw_bytes = path.read_bytes()
    try:
        doc = tomllib.loads(raw_bytes.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path.name} is not valid TOML: {exc}") from exc
    where = path.name

    meta = doc.get("dataset") or {}
    roles = doc.get("roles") or {}
    for key in ("key", "name"):
        if not meta.get(key):
            raise ConfigError(f"{where}: [dataset].{key} is required")
    if not _NAME_RE.match(meta["key"]):
        raise ConfigError(f"{where}: dataset key '{meta['key']}' must be lower_snake_case")

    codesets: dict[str, CodeSet] = {}
    for name, body in (doc.get("codesets") or {}).items():
        treatment = body.get("treatment", "keep_and_flag")
        if treatment not in TREATMENTS:
            raise ConfigError(f"{where}: codeset '{name}' has unknown treatment '{treatment}'")
        documented = _parse_codes(name, body.get("documented"), where)
        undocumented = _parse_codes(name, body.get("undocumented"), where)
        if not documented:
            raise ConfigError(f"{where}: codeset '{name}' has no documented codes")
        overlap = set(documented) & set(undocumented)
        if overlap:
            raise ConfigError(f"{where}: codeset '{name}' lists {sorted(overlap)} as both documented and undocumented")
        groups: dict[str, tuple[int, ...]] = {}
        for gname, gcodes in (body.get("groups") or {}).items():
            if not _NAME_RE.match(gname):
                raise ConfigError(f"{where}: group '{gname}' in codeset '{name}' must be lower_snake_case")
            try:
                groups[gname] = tuple(int(c) for c in gcodes)
            except (TypeError, ValueError) as exc:
                raise ConfigError(f"{where}: group '{gname}' in codeset '{name}' must list integer codes") from exc
        if groups:
            listed = [c for codes in groups.values() for c in codes]
            all_codes = set(documented) | set(undocumented)
            if len(listed) != len(set(listed)) or set(listed) != all_codes:
                raise ConfigError(f"{where}: groups of codeset '{name}' must cover every code exactly once")
        codesets[name] = CodeSet(name, treatment, documented, undocumented, groups)

    periods = tuple(Period(str(p["key"]), str(p["month"])) for p in doc.get("periods", []))
    period_keys = {p.key for p in periods}

    columns: list[ColumnSpec] = []
    allowed_fields = set(ColumnSpec.__dataclass_fields__)
    for i, body in enumerate(doc.get("columns", []), start=1):
        unknown = set(body) - allowed_fields
        if unknown:
            raise ConfigError(f"{where}: column #{i} has unknown fields {sorted(unknown)}")
        try:
            col = ColumnSpec(**body)
        except TypeError as exc:
            raise ConfigError(f"{where}: column #{i} is incomplete: {exc}") from exc
        label = f"{where}: column '{col.name}'"
        if not _NAME_RE.match(col.name):
            raise ConfigError(f"{label}: canonical names must be lower_snake_case")
        if col.type not in COLUMN_TYPES:
            raise ConfigError(f"{label}: unknown type '{col.type}'")
        if col.role not in ROLES:
            raise ConfigError(f"{label}: unknown role '{col.role}'")
        if col.type == "code" and col.codeset not in codesets:
            raise ConfigError(f"{label}: type 'code' needs a defined codeset (got '{col.codeset}')")
        if col.type != "code" and col.codeset:
            raise ConfigError(f"{label}: only 'code' columns may have a codeset")
        if col.role == "monthly" and (not col.group or col.period not in period_keys):
            raise ConfigError(f"{label}: monthly columns need a group and a known period")
        if col.min is not None and col.max is not None and col.min > col.max:
            raise ConfigError(f"{label}: min is greater than max")
        columns.append(col)

    if not columns:
        raise ConfigError(f"{where}: no columns defined")
    for attr in ("name", "source"):
        values = [getattr(c, attr) for c in columns]
        dupes = sorted({v for v in values if values.count(v) > 1})
        if dupes:
            raise ConfigError(f"{where}: duplicate column {attr}s {dupes}")

    id_column = roles.get("id")
    target_column = roles.get("target")
    names = {c.name for c in columns}
    if id_column not in names:
        raise ConfigError(f"{where}: [roles].id must name a defined column")
    if target_column not in names:
        raise ConfigError(f"{where}: [roles].target must name a defined column")
    id_spec = next(c for c in columns if c.name == id_column)
    if id_spec.role != "id" or not id_spec.unique:
        raise ConfigError(f"{where}: the id column must have role 'id' and unique = true")
    target_spec = next(c for c in columns if c.name == target_column)
    if target_spec.role != "target" or target_spec.type != "code":
        raise ConfigError(f"{where}: the target column must have role 'target' and type 'code'")
    if set(codesets[target_spec.codeset].all_codes) != {0, 1}:
        raise ConfigError(f"{where}: the target codeset must contain exactly the codes 0 and 1")
    if len([c for c in columns if c.role in ("id", "target")]) != 2:
        raise ConfigError(f"{where}: exactly one id and one target column are allowed")

    return DatasetSpec(
        key=meta["key"],
        name=meta["name"],
        path=path,
        sha256_of_spec=hashlib.sha256(raw_bytes).hexdigest(),
        meta=meta,
        id_column=id_column,
        target_column=target_column,
        positive_label=int(roles.get("positive_label", 1)),
        columns=tuple(columns),
        codesets=codesets,
        periods=periods,
        features=doc.get("features") or {},
    )
