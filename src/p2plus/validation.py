"""Specification-driven type conversion and validation.

Every check produces a Finding, including checks that pass, so the Data Quality page
can show the full list of what was tested. Severity:

* pass     the check ran and found nothing
* info     a documented, expected property of the data (e.g. negative bill amounts)
* warning  something that needs a recorded decision but does not block loading
* error    blocks loading; the run fails loudly and nothing is written to the database
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from p2plus.spec import ColumnSpec, DatasetSpec

SEVERITIES = ("pass", "info", "warning", "error")
_MAX_EXAMPLES = 5


@dataclass(frozen=True)
class Finding:
    check_id: str
    title: str
    severity: str
    column: str | None = None
    affected_rows: int = 0
    share: float = 0.0
    detail: str = ""
    treatment: str = ""
    reason: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def findings_frame(findings: list[Finding]) -> pd.DataFrame:
    cols = list(Finding.__dataclass_fields__)
    return pd.DataFrame([f.as_dict() for f in findings], columns=cols)


def has_errors(findings: list[Finding]) -> bool:
    return any(f.severity == "error" for f in findings)


def _examples(values: pd.Series) -> str:
    uniq = pd.unique(values.astype(str))[:_MAX_EXAMPLES]
    return ", ".join(repr(v) for v in uniq)


# --------------------------------------------------------------------------------
# Type conversion
# --------------------------------------------------------------------------------
def coerce_types(raw: pd.DataFrame, spec: DatasetSpec) -> tuple[pd.DataFrame, list[Finding]]:
    """Convert raw source values to the specification's types.

    Returns the typed frame with canonical column names. Values that cannot be
    converted exactly become errors; nothing is rounded or dropped silently."""
    n = len(raw)
    typed: dict[str, pd.Series] = {}
    findings: list[Finding] = []
    for col in spec.columns:
        series = raw[col.source]
        blank = series.isna() | series.astype(str).str.strip().eq("")
        numeric = pd.to_numeric(series.where(~blank), errors="coerce")
        bad = numeric.isna() & ~blank
        if bad.any():
            findings.append(Finding(
                "type.numeric", "Value is not a number", "error", col.name, int(bad.sum()), bad.sum() / n,
                detail=f"Examples: {_examples(series[bad])}",
                reason="Every column in this specification is numeric",
            ))
        if col.type in ("integer", "code"):
            finite = numeric.dropna()
            fractional = finite[~np.isclose(finite, np.round(finite), rtol=0, atol=0)]
            if len(fractional):
                findings.append(Finding(
                    "type.integer", "Value is not a whole number", "error", col.name, len(fractional),
                    len(fractional) / n, detail=f"Examples: {_examples(fractional)}",
                    reason=f"Type '{col.type}' requires whole numbers",
                ))
                numeric = numeric.where(~numeric.index.isin(fractional.index))
            typed[col.name] = numeric.round().astype("Int64")
        else:
            typed[col.name] = numeric.astype("Float64")

        missing = int(blank.sum())
        if missing and not col.nullable:
            findings.append(Finding(
                "completeness", "Missing values in a required column", "error", col.name, missing, missing / n,
                reason="The specification marks this column as required",
            ))
    frame = pd.DataFrame(typed)
    if not any(f.severity == "error" for f in findings):
        findings.append(Finding(
            "type.all", "All values converted to their declared types", "pass",
            detail=f"{len(spec.columns)} columns, {n:,} rows",
        ))
    return frame, findings


# --------------------------------------------------------------------------------
# Rules
# --------------------------------------------------------------------------------
def _check_codes(frame: pd.DataFrame, col: ColumnSpec, spec: DatasetSpec) -> list[Finding]:
    codeset = spec.codesets[col.codeset]
    values = frame[col.name].dropna()
    n = len(frame)
    out: list[Finding] = []
    unknown = values[~values.isin(list(codeset.all_codes))]
    if len(unknown):
        out.append(Finding(
            "codes.unknown", "Code not defined in the specification", "error", col.name, len(unknown),
            len(unknown) / n, detail=f"Codes: {sorted(int(v) for v in pd.unique(unknown))}",
            reason="A code in neither the documented nor the undocumented list has no agreed meaning",
        ))
    undocumented = values[values.isin(list(codeset.undocumented))]
    if len(undocumented):
        counts = undocumented.value_counts().sort_index()
        detail = "; ".join(f"{int(code)}: {int(cnt):,}" for code, cnt in counts.items())
        if codeset.treatment == "reject":
            out.append(Finding(
                "codes.undocumented", "Undocumented code in a column that rejects them", "error", col.name,
                len(undocumented), len(undocumented) / n, detail=detail,
                reason="The specification does not allow undocumented codes here",
            ))
        else:
            out.append(Finding(
                "codes.undocumented", "Undocumented code present", "warning", col.name, len(undocumented),
                len(undocumented) / n, detail=detail, treatment="Kept as delivered and flagged",
                reason="The official description does not define these codes; their meaning is an assumption "
                       "to be tested, so they are never merged into documented codes silently",
            ))
    if not len(unknown) and not len(undocumented):
        out.append(Finding("codes.valid", "All codes documented", "pass", col.name))
    return out


def _check_range(frame: pd.DataFrame, col: ColumnSpec) -> list[Finding]:
    values = frame[col.name].dropna()
    n = len(frame)
    out: list[Finding] = []
    if col.min is not None:
        below = values[values < col.min]
        if len(below):
            out.append(Finding(
                "range.min", f"Value below the declared minimum ({col.min:g})", "error", col.name, len(below),
                len(below) / n, detail=f"Lowest: {below.min()}", reason="Declared bound in the specification",
            ))
    if col.max is not None:
        above = values[values > col.max]
        if len(above):
            out.append(Finding(
                "range.max", f"Value above the declared maximum ({col.max:g})", "error", col.name, len(above),
                len(above) / n, detail=f"Highest: {above.max()}", reason="Declared bound in the specification",
            ))
    if (col.min is not None or col.max is not None) and not out:
        bounds = f"[{'' if col.min is None else f'{col.min:g}'}, {'' if col.max is None else f'{col.max:g}'}]"
        out.append(Finding("range.valid", f"All values within {bounds}", "pass", col.name))
    if col.type == "numeric" and col.min is None:
        negative = values[values < 0]
        if len(negative):
            out.append(Finding(
                "range.negative", "Negative values present", "info", col.name, len(negative), len(negative) / n,
                detail=f"Lowest: {negative.min():,.0f}", treatment="Kept as delivered",
                reason="Allowed by the specification (for bill amounts, a negative value is read as a credit "
                       "balance; this reading is an assumption)",
            ))
    return out


def validate(frame: pd.DataFrame, spec: DatasetSpec, *, source_rows: int | None = None) -> list[Finding]:
    """Run every rule in the specification against the typed frame."""
    n = len(frame)
    findings: list[Finding] = []

    # Row count against the published figure.
    if spec.expected_rows is not None:
        if n == spec.expected_rows:
            findings.append(Finding("rows.expected", f"Row count matches the published {n:,}", "pass"))
        else:
            findings.append(Finding(
                "rows.expected", "Row count differs from the published figure", "warning", None,
                abs(n - spec.expected_rows), detail=f"Read {n:,}; published {spec.expected_rows:,}",
                reason="Either the file differs from the published version or rows were lost while reading",
            ))
    if source_rows is not None:
        if source_rows == n:
            findings.append(Finding("rows.read", "Rows read equal physical rows in the file", "pass",
                                    detail=f"{n:,} rows"))
        else:
            findings.append(Finding(
                "rows.read", "Rows read differ from physical rows in the file", "error", None,
                abs(source_rows - n), detail=f"Reader {n:,}; independent count {source_rows:,}",
                reason="Rows must never be dropped silently",
            ))

    # Uniqueness.
    for col in spec.columns:
        if col.unique:
            dup = frame[col.name].duplicated(keep=False) & frame[col.name].notna()
            if dup.any():
                findings.append(Finding(
                    "unique", "Duplicate values in a unique column", "error", col.name, int(dup.sum()),
                    dup.sum() / n, detail=f"Examples: {_examples(frame.loc[dup, col.name])}",
                    reason="The identifier must identify exactly one row",
                ))
            else:
                findings.append(Finding("unique", "Identifier is unique", "pass", col.name))

    # Codes and ranges.
    for col in spec.columns:
        if col.type == "code":
            findings.extend(_check_codes(frame, col, spec))
        findings.extend(_check_range(frame, col))

    # Exact duplicate records ignoring the identifier.
    others = [c.name for c in spec.columns if c.name != spec.id_column]
    dup_rows = frame.duplicated(subset=others, keep=False)
    if dup_rows.any():
        groups = frame.loc[dup_rows].groupby(others, dropna=False).ngroups
        findings.append(Finding(
            "duplicates.records", "Identical records under different identifiers", "warning", None,
            int(dup_rows.sum()), dup_rows.sum() / n,
            detail=f"{int(dup_rows.sum()):,} rows in {groups:,} groups",
            treatment="Kept; reviewed before splitting",
            reason="Could be distinct clients with identical histories (e.g. inactive accounts) or duplicated "
                   "records; duplicated records in different partitions would make test results optimistic",
        ))
    else:
        findings.append(Finding("duplicates.records", "No identical records under different identifiers", "pass"))

    # Target summary (informational; label-free checks above do not depend on it).
    target = frame[spec.target_column].dropna()
    if len(target):
        bads = int((target == spec.positive_label).sum())
        findings.append(Finding(
            "target.rate", "Default rate in the full file", "info", spec.target_column, bads, bads / n,
            detail=f"{bads:,} defaults of {n:,} ({bads / n:.2%})",
            reason="Reported for planning; label-aware analysis is done on the Train partition only",
        ))
    return findings


def extra_column_findings(extra: tuple[str, ...]) -> list[Finding]:
    if not extra:
        return [Finding("schema.columns", "File columns match the specification", "pass")]
    return [Finding(
        "schema.columns", "Columns in the file that the specification does not describe", "warning", None, 0, 0.0,
        detail=", ".join(extra), treatment="Ignored", reason="Only specified columns are loaded",
    )]
