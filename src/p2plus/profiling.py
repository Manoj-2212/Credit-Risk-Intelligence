"""Label-free column profiling for the Data Quality page.

Profiling uses all rows because it involves no label and fits no parameter that a
model later uses (Blueprint v3, section 5.5)."""

from __future__ import annotations

import pandas as pd

from p2plus.spec import DatasetSpec


def column_profile(frame: pd.DataFrame, spec: DatasetSpec) -> pd.DataFrame:
    rows = []
    n = len(frame)
    for order, col in enumerate(spec.columns, start=1):
        s = frame[col.name]
        values = s.dropna().astype("float64")
        undocumented = 0
        if col.type == "code":
            undocumented = int(values.isin(list(spec.codesets[col.codeset].undocumented)).sum())
        rows.append({
            "order": order,
            "column": col.name,
            "source_column": col.source,
            "description": col.description,
            "role": col.role,
            "type": col.type,
            "group": col.group,
            "period": col.period,
            "month": spec.period_month(col.period),
            "unit": col.unit,
            "rows": n,
            "missing": int(s.isna().sum()),
            "missing_share": float(s.isna().mean()) if n else 0.0,
            "distinct": int(values.nunique()),
            "min": float(values.min()) if len(values) else None,
            "p01": float(values.quantile(0.01)) if len(values) else None,
            "median": float(values.median()) if len(values) else None,
            "p99": float(values.quantile(0.99)) if len(values) else None,
            "max": float(values.max()) if len(values) else None,
            "mean": float(values.mean()) if len(values) else None,
            "zero_share": float((values == 0).mean()) if len(values) else 0.0,
            "negative_share": float((values < 0).mean()) if len(values) else 0.0,
            "undocumented": undocumented,
            "undocumented_share": undocumented / n if n else 0.0,
        })
    return pd.DataFrame(rows)


def code_values(frame: pd.DataFrame, spec: DatasetSpec) -> pd.DataFrame:
    """Frequency of every code in every coded column, with its documentation status."""
    rows = []
    n = len(frame)
    for col in spec.columns:
        if col.type != "code" or col.role == "target":
            continue
        codeset = spec.codesets[col.codeset]
        counts = frame[col.name].value_counts(dropna=False)
        for code, count in counts.items():
            if pd.isna(code):
                status, label, code_value = "missing", "Missing", None
            else:
                code_value = int(code)
                if code_value in codeset.documented:
                    status = "documented"
                elif code_value in codeset.undocumented:
                    status = "undocumented"
                else:
                    status = "unknown"
                label = codeset.label(code_value)
            rows.append({
                "column": col.name,
                "codeset": col.codeset,
                "group": col.group or col.name,
                "period": col.period,
                "month": spec.period_month(col.period),
                "code": code_value,
                "label": label,
                "status": status,
                "count": int(count),
                "share": int(count) / n if n else 0.0,
            })
    out = pd.DataFrame(rows)
    if not out.empty:
        out = out.sort_values(["group", "month", "column", "code"], na_position="last").reset_index(drop=True)
    return out
