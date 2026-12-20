from pathlib import Path

import pytest

from p2plus.errors import ConfigError
from p2plus.spec import load_spec


def test_uci_spec_structure(spec):
    assert spec.key == "uci_credit_card"
    assert len(spec.columns) == 25
    assert spec.id_column == "client_id" and spec.target_column == "default_next_month"
    mapping = spec.source_to_name()
    assert mapping["PAY_0"] == "status_m1"          # the file has no PAY_1
    assert mapping["PAY_2"] == "status_m2"
    assert mapping["default payment next month"] == "default_next_month"
    assert {c.name for c in spec.by_role("sensitive")} == {"sex", "age"}
    assert [p.month for p in spec.periods] == ["2005-09", "2005-08", "2005-07", "2005-06", "2005-05", "2005-04"]
    assert spec.codesets["repayment_status"].undocumented.keys() == {-2, 0}
    assert len(spec.sha256_of_spec) == 64


def _write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "spec.toml"
    path.write_text(body, encoding="utf-8")
    return path


BASE = """
[dataset]
key = "toy"
name = "Toy"
[roles]
id = "row_id"
target = "bad"
[codesets.flag]
documented = { "0" = "No", "1" = "Yes" }
[[columns]]
source = "ID"
name = "row_id"
type = "integer"
role = "id"
unique = true
[[columns]]
source = "Y"
name = "bad"
type = "code"
codeset = "flag"
role = "target"
"""


def test_minimal_spec_loads(tmp_path):
    spec = load_spec(_write(tmp_path, BASE))
    assert [c.name for c in spec.columns] == ["row_id", "bad"]


@pytest.mark.parametrize("extra, message", [
    ('[[columns]]\nsource = "ID"\nname = "x"\ntype = "integer"\nrole = "profile"\n', "duplicate column sources"),
    ('[[columns]]\nsource = "A"\nname = "a"\ntype = "code"\nrole = "profile"\n', "codeset"),
    ('[[columns]]\nsource = "A"\nname = "a"\ntype = "float"\nrole = "profile"\n', "unknown type"),
    ('[[columns]]\nsource = "A"\nname = "BadName"\ntype = "integer"\nrole = "profile"\n', "lower_snake_case"),
    ('[[columns]]\nsource = "A"\nname = "a"\ntype = "integer"\nrole = "monthly"\n', "monthly"),
    ('[[columns]]\nsource = "A"\nname = "a"\ntype = "integer"\nrole = "profile"\nmin = 5\nmax = 1\n', "min is greater"),
    ('[[columns]]\nsource = "A"\nname = "a"\ntype = "integer"\nrole = "profile"\nsurprise = 1\n', "unknown fields"),
])
def test_invalid_specs_are_rejected(tmp_path, extra, message):
    with pytest.raises(ConfigError, match=message):
        load_spec(_write(tmp_path, BASE + extra))


def test_target_codeset_must_be_binary(tmp_path):
    body = BASE.replace('documented = { "0" = "No", "1" = "Yes" }', 'documented = { "0" = "No", "2" = "Yes" }')
    with pytest.raises(ConfigError, match="exactly the codes 0 and 1"):
        load_spec(_write(tmp_path, body))


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_spec(tmp_path / "nope.toml")
