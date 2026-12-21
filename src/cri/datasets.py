"""One description of a dataset that every analysis, model and page can use.

Two kinds of dataset exist:

* specification datasets (UCI) are described by a TOML file in datasets/ and have the
  curated SQL feature library from Phase 2;
* uploaded datasets are described by a saved mapping in datasets/user/<key>.json and get a
  plain feature view over their own raw table.

Both are turned into a `Dataset`, so nothing downstream needs to know which kind it is.
Keys are unique across both kinds and an uploaded dataset can never take the key of a
specification dataset, which keeps every dataset's tables and artefacts apart.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from cri.errors import ConfigError
from cri.settings import Settings
from cri.spec import DatasetSpec, load_spec

KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
UPLOAD_PREFIX = "u_"


@dataclass(frozen=True)
class FeatureInfo:
    name: str             # column in the feature view
    label: str            # business wording
    kind: str             # numeric | category
    family: str
    description: str
    in_base: bool = False  # part of the profile-only set (S0)


@dataclass(frozen=True)
class Dataset:
    key: str
    name: str
    kind: str                         # specification | uploaded
    raw_table: str
    id_column: str
    target_column: str
    positive_label: int
    feature_view: str                 # qualified SQL name
    features: tuple[FeatureInfo, ...]
    # business fields: name -> raw column (exposure, balance, income, date, age)
    business: dict[str, str] = field(default_factory=dict)
    sensitive: tuple[str, ...] = ()
    entity_label: str = "account"
    outcome_label: str = "default"
    currency: str = ""
    meta: dict = field(default_factory=dict)
    spec: DatasetSpec | None = None
    config: dict | None = None

    @property
    def entity_plural(self) -> str:
        return self.entity_label + "s"

    def feature(self, name: str) -> FeatureInfo:
        for f in self.features:
            if f.name == name:
                return f
        raise KeyError(name)

    def label_of(self, name: str) -> str:
        try:
            return self.feature(name).label
        except KeyError:
            return name.replace("_", " ").capitalize()


# --------------------------------------------------------------------------------
# Business wording for the UCI feature library (Phase 2 names -> plain language)

# What an empty value means for UCI features where "not recorded" would mislead.
UCI_MISSING_LABELS = {
    "months_since_delay2plus": "No serious delay in 6 months",
    "payment_ratio_latest": "No bill to repay",
    "payment_ratio_avg": "No bill to repay",
    "payment_ratio_min": "No bill to repay",
    "paid_to_billed_6m": "No bill to repay",
}

UCI_LABELS = {
    "credit_limit": "Credit limit",
    "education_group": "Education",
    "education_undocumented": "Education not recorded clearly",
    "marital_status_group": "Marital status",
    "marital_status_undocumented": "Marital status not recorded clearly",
    "status_latest_group": "Latest repayment status",
    "delay_months_latest": "Months late, latest month",
    "max_delay_3m": "Worst delay, last 3 months",
    "max_delay_6m": "Worst delay, last 6 months",
    "months_delay2plus_3m": "Months 2+ months late, last 3 months",
    "months_delay2plus_6m": "Months 2+ months late, last 6 months",
    "months_since_delay2plus": "Months since a serious delay",
    "months_paid_duly_6m": "Months paid in full",
    "months_no_consumption_6m": "Months with no card use",
    "months_revolving_6m": "Months paying the minimum (revolving)",
    "utilisation_latest": "Credit used, latest month",
    "utilisation_avg_6m": "Credit used, 6-month average",
    "utilisation_max_6m": "Credit used, 6-month peak",
    "utilisation_trend_6m": "Trend in credit used",
    "bill_change_6m_rel_limit": "Change in balance over 6 months",
    "payment_ratio_latest": "Share of bill repaid, latest month",
    "payment_ratio_avg": "Share of bill repaid, average",
    "payment_ratio_min": "Share of bill repaid, lowest month",
    "payment_ratio_months": "Months with a bill to repay",
    "paid_to_billed_6m": "Total repaid vs total billed",
    "paid_total_6m_rel_limit": "Total repaid vs credit limit",
    "months_credit_balance_6m": "Months in credit (overpaid)",
    "months_inactive_6m": "Inactive months",
    "payment_ratio_undefined": "No bill to repay in latest month",
}


def _spec_dataset(spec: DatasetSpec) -> Dataset:
    from cri.features import feature_catalog, object_names

    feats = tuple(
        FeatureInfo(f.name, UCI_LABELS.get(f.name, f.name.replace("_", " ").capitalize()),
                    "category" if f.kind == "category" else "numeric", f.family, f.description, "S0" in f.sets)
        for f in feature_catalog(spec))
    business = {}
    limit = spec.features.get("credit_limit")
    if limit:
        business["exposure"] = limit
    bills = [c.name for c in spec.by_role("monthly") if c.group == spec.features.get("bill_group")]
    if bills:
        business["balance"] = bills[0]          # latest month's bill
    sensitive = tuple(c.name for c in spec.by_role("sensitive"))
    if "age" in sensitive:
        business["age"] = "age"
    return Dataset(
        key=spec.key, name=spec.name, kind="specification", raw_table=spec.raw_table, id_column=spec.id_column,
        target_column=spec.target_column, positive_label=spec.positive_label,
        feature_view=object_names(spec)["features"], features=feats, business=business, sensitive=sensitive,
        entity_label="account", outcome_label="default next month", currency="NT$",
        meta={**dict(spec.meta), "missing_labels": UCI_MISSING_LABELS},
        spec=spec)


def _uploaded_dataset(config: dict) -> Dataset:
    feats = tuple(
        FeatureInfo(c["name"], c.get("label") or c["source"], "category" if c["role"] == "category" else "numeric",
                    "Uploaded", f"Column '{c['source']}' from the uploaded file")
        for c in config["columns"] if c["role"] in ("numeric", "category"))
    business = {k: v for k, v in (config.get("business") or {}).items() if v}
    sensitive = tuple(c["name"] for c in config["columns"] if c["role"] == "sensitive")
    key = config["key"]
    return Dataset(
        key=key, name=config["name"], kind="uploaded", raw_table=key, id_column="entity_id",
        target_column="target", positive_label=1, feature_view=f'features."{key}_client"', features=feats,
        business=business, sensitive=sensitive, entity_label=config.get("entity_label", "loan"),
        outcome_label=config["outcome"].get("label", "default"), currency=config.get("currency", ""),
        meta={"population": config.get("description", ""), "source_file": config.get("source_file", ""),
              "publisher": "Uploaded by a user", "licence": config.get("licence", "Not recorded")},
        config=config)


# --------------------------------------------------------------------------------

def user_dir(settings: Settings) -> Path:
    return settings.datasets_dir / "user"


def config_path(settings: Settings, key: str) -> Path:
    return user_dir(settings) / f"{key}.json"


def list_datasets(settings: Settings) -> list[dict]:
    """Every dataset the platform knows: specification files, then saved uploads."""
    out = []
    for path in sorted(settings.datasets_dir.glob("*.toml")):
        try:
            spec = load_spec(path)
        except ConfigError:
            continue
        out.append({"key": spec.key, "name": spec.name, "kind": "specification"})
    udir = user_dir(settings)
    if udir.is_dir():
        for path in sorted(udir.glob("*.json")):
            try:
                cfg = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            out.append({"key": cfg.get("key", path.stem), "name": cfg.get("name", path.stem), "kind": "uploaded"})
    return out


def spec_keys(settings: Settings) -> set[str]:
    return {d["key"] for d in list_datasets(settings) if d["kind"] == "specification"}


def load_dataset(settings: Settings, key: str | None = None) -> Dataset:
    key = key or settings.active_dataset
    spec_path = settings.dataset_spec_path(key)
    if spec_path.is_file():
        return _spec_dataset(load_spec(spec_path))
    cfg_path = config_path(settings, key)
    if cfg_path.is_file():
        try:
            return _uploaded_dataset(json.loads(cfg_path.read_text(encoding="utf-8")))
        except (KeyError, ValueError) as exc:
            raise ConfigError(f"Saved configuration {cfg_path.name} is damaged: {exc}") from exc
    raise ConfigError(f"Unknown dataset '{key}'. Known: {', '.join(d['key'] for d in list_datasets(settings))}")


def make_key(name: str, taken: set[str]) -> str:
    """A new, unused key for an uploaded dataset, derived from its name."""
    stem = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:30] or "dataset"
    if not stem[0].isalpha():
        stem = "d_" + stem
    base = UPLOAD_PREFIX + stem
    key, n = base, 2
    while key in taken:
        key = f"{base}_{n}"
        n += 1
    if not KEY_RE.match(key):
        raise ConfigError(f"Cannot make a valid key from '{name}'")
    return key
