import csv

import pytest

from p2plus.errors import SourceFileError
from p2plus.profiling import code_values, column_profile
from p2plus.source import read_source
from p2plus.synthetic import generate_frame, write_source_csv
from p2plus.validation import coerce_types


def test_generator_is_deterministic(spec):
    a = generate_frame(spec, 500, seed=7)
    b = generate_frame(spec, 500, seed=7)
    c = generate_frame(spec, 500, seed=8)
    assert a.equals(b)
    assert not a.equals(c)
    assert list(a.columns) == [col.name for col in spec.columns]


def test_written_csv_round_trips_through_the_reader(spec, tmp_path):
    path = write_source_csv(spec, tmp_path / "synthetic.csv", n_rows=300, seed=3)
    with path.open(encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    assert rows[0][1] == "X1" and rows[0][-1] == "Y"          # extra label row, like the real file
    assert rows[1][0] == "ID" and "PAY_0" in rows[1] and "PAY_1" not in rows[1]
    table = read_source(path, spec)
    assert len(table.frame) == 300 and table.physical_rows == 300
    assert table.extra_columns == ()
    typed, findings = coerce_types(table.frame, spec)
    assert not [f for f in findings if f.severity == "error"]
    assert typed.equals(generate_frame(spec, 300, seed=3).astype(typed.dtypes.to_dict()))


def test_missing_column_fails_loudly(spec, tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("junk\nID,LIMIT_BAL\n1,1000\n", encoding="utf-8")
    with pytest.raises(SourceFileError, match="Missing columns"):
        read_source(path, spec)


def test_unsupported_extension(spec, tmp_path):
    path = tmp_path / "file.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(SourceFileError, match="Unsupported"):
        read_source(path, spec)


def test_profiles(spec):
    frame = generate_frame(spec, 1000, seed=2)
    typed = frame.astype({c.name: ("Float64" if c.type == "numeric" else "Int64") for c in spec.columns})
    prof = column_profile(typed, spec)
    assert len(prof) == len(spec.columns)
    edu = prof.set_index("column").loc["education"]
    assert edu["undocumented"] == int(frame["education"].isin([0, 5, 6]).sum())
    codes = code_values(typed, spec)
    shares = codes.groupby("column")["share"].sum()
    assert shares.round(9).eq(1.0).all()
    assert "default_next_month" not in set(codes["column"])     # label-free
