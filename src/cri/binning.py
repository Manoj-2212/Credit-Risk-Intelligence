"""Binning learned from Train only, shared by the risk-factor analysis and the scorecard.

Numeric factors get up to 10 quantile bins (a whole number with few distinct values gets
one bin per value); categories keep levels that cover at least 1% of Train and group the
rest as "Other". Missing values always get their own bin, "Not recorded", because
"missing" is itself information and must never be silently filled with a number.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

MISSING = "Not recorded"
OTHER = "Other"


def fmt_number(x: float) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    a = abs(x)
    if a >= 1e6:
        return f"{x / 1e6:,.1f}m"
    if a >= 1e4:
        return f"{x / 1e3:,.0f}k"
    if a >= 100 or float(x).is_integer():
        return f"{x:,.0f}"
    if a >= 1:
        return f"{x:,.2f}".rstrip("0").rstrip(".")
    return f"{x:.2f}"


@dataclass(frozen=True)
class Binner:
    feature: str
    kind: str                       # numeric | category
    edges: tuple[float, ...] = ()   # inner cut points for numeric (right-open bins)
    values: tuple[float, ...] = ()  # numeric with few distinct values: one bin per value
    levels: tuple[str, ...] = ()    # kept category levels

    def labels(self) -> list[str]:
        if self.kind == "category":
            return list(self.levels) + [OTHER]
        if self.values:
            return [fmt_number(v) for v in self.values]
        e = self.edges
        if not e:
            return ["All values"]
        out = [f"Below {fmt_number(e[0])}"]
        out += [f"{fmt_number(a)} to {fmt_number(b)}" for a, b in zip(e[:-1], e[1:])]
        out.append(f"{fmt_number(e[-1])} and above")
        return out

    def transform(self, s: pd.Series) -> pd.Series:
        """Bin label for each value (categorical with a fixed order, missing last)."""
        labels = self.labels()
        order = labels + [MISSING]
        if self.kind == "category":
            text = s.astype("string")
            out = text.where(text.isin(self.levels), OTHER)
            out = out.where(s.notna(), MISSING)
        else:
            x = pd.to_numeric(s, errors="coerce").astype(float)
            if self.values:
                vals = np.asarray(self.values)
                idx = np.searchsorted(vals, x.fillna(np.inf).to_numpy(), side="right") - 1
                idx = np.clip(idx, 0, len(vals) - 1)
                out = pd.Series(np.asarray(labels, dtype=object)[idx], index=s.index)
            else:
                idx = np.searchsorted(np.asarray(self.edges), x.fillna(0).to_numpy(), side="right")
                out = pd.Series(np.asarray(labels, dtype=object)[idx], index=s.index)
            out = out.where(x.notna(), MISSING)
        return pd.Categorical(out.astype(object), categories=order, ordered=True)


def fit_binner(feature: str, kind: str, train: pd.Series, *, max_bins: int = 10, min_share: float = 0.01) -> Binner:
    if kind == "category":
        shares = train.dropna().astype(str).value_counts(normalize=True)
        keep = tuple(shares[shares >= min_share].index)
        return Binner(feature, "category", levels=tuple(sorted(keep, key=lambda v: (-shares[v], v))))
    x = pd.to_numeric(train, errors="coerce").dropna().astype(float)
    if x.empty:
        return Binner(feature, "numeric")
    distinct = np.unique(x)
    if len(distinct) <= max_bins and np.all(np.mod(distinct, 1) == 0):
        return Binner(feature, "numeric", values=tuple(float(v) for v in distinct))
    qs = np.quantile(x, np.linspace(0, 1, max_bins + 1)[1:-1])
    edges = tuple(float(v) for v in np.unique(qs) if v > x.min())
    return Binner(feature, "numeric", edges=edges)


def bin_table(labels: pd.Series, target: pd.Series) -> pd.DataFrame:
    """Accounts, defaults, rate and WoE per bin (WoE = ln(%good / %bad), +0.5 smoothing)."""
    df = pd.DataFrame({"bin": labels, "y": target.to_numpy()})
    g = df.groupby("bin", observed=False)["y"].agg(["size", "sum"]).rename(columns={"size": "accounts",
                                                                                     "sum": "defaults"})
    g = g[g["accounts"] > 0].copy()
    goods = g["accounts"] - g["defaults"]
    total_good, total_bad = goods.sum(), g["defaults"].sum()
    k = len(g)
    pg = (goods + 0.5) / (total_good + 0.5 * k)
    pb = (g["defaults"] + 0.5) / (total_bad + 0.5 * k)
    g["woe"] = np.log(pg / pb)
    g["iv_part"] = (pg - pb) * g["woe"]
    g["rate"] = g["defaults"] / g["accounts"]
    g["order"] = range(len(g))
    return g.reset_index()
