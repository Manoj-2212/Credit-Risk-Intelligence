"""Synthetic data in the exact layout of the UCI source file.

Purpose: develop and test every pipeline stage and dashboard page before (or without)
the real file. The generator writes a CSV with the same two header rows and source
column names as the real .xls, so it goes through the identical ingestion path.

Synthetic data has plausible structure (delinquency that persists month to month,
bills tied to credit limits, default more likely after recent delays) but it is NOT
the UCI data. Nothing computed from it is a result; the dashboard labels it.
"""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pandas as pd

from p2plus.spec import DatasetSpec


def _status_code(delinquency: np.ndarray, state: np.ndarray) -> np.ndarray:
    # state: 0 = no consumption (-2), 1 = paid in full (-1), 2 = revolving (0)
    base = np.choose(state, [-2, -1, 0])
    return np.where(delinquency > 0, np.minimum(delinquency, 8), base)


def generate_frame(spec: DatasetSpec, n_rows: int = 30_000, seed: int = 20251001) -> pd.DataFrame:
    """Return a frame with canonical column names and synthetic values."""
    if n_rows < 100:
        raise ValueError("n_rows must be at least 100")
    rng = np.random.default_rng(seed)
    n = n_rows

    risk = rng.normal(size=n)                                   # latent creditworthiness
    limit = np.exp(rng.normal(11.6 - 0.35 * risk, 0.75))
    limit = np.clip(np.round(limit / 10_000) * 10_000, 10_000, 1_000_000)
    sex = rng.choice([1, 2], size=n, p=[0.4, 0.6])
    education = rng.choice([1, 2, 3, 4, 5, 6, 0], size=n, p=[0.35, 0.465, 0.165, 0.004, 0.009, 0.002, 0.005])
    marriage = rng.choice([1, 2, 3, 0], size=n, p=[0.455, 0.532, 0.011, 0.002])
    age = np.clip(np.round(21 + rng.gamma(4.0, 3.6, size=n)), 21, 79).astype(int)

    periods = [p.key for p in spec.periods]                     # m1 (latest) ... m6 (oldest)
    chronological = list(reversed(periods))
    status, bill, paid = {}, {}, {}
    delinquency = np.zeros(n, dtype=int)
    state = rng.choice([0, 1, 2], size=n, p=[0.13, 0.20, 0.67])
    utilisation = np.clip(rng.beta(1.2, 2.2, size=n) + 0.08 * risk, 0, 1.1)
    previous_bill = limit * utilisation
    for key in chronological:
        miss_prob = 1 / (1 + np.exp(-(-2.9 + 1.1 * risk + 1.6 * (delinquency > 0))))
        missed = rng.random(n) < miss_prob
        delinquency = np.where(missed, np.where(delinquency > 0, delinquency + 1, 1 + (rng.random(n) < 0.6)), 0)
        switch = rng.random(n) < 0.15
        state = np.where(switch, rng.choice([0, 1, 2], size=n, p=[0.13, 0.20, 0.67]), state)
        status[key] = _status_code(delinquency, state)

        drift = rng.normal(1.0, 0.08, size=n)
        current_bill = np.where(state == 0, 0.0, np.clip(previous_bill * drift, 0, limit * 1.1))
        credit_balance = rng.random(n) < 0.012
        current_bill = np.where(credit_balance, -np.round(rng.exponential(2_000, size=n)), current_bill)
        bill[key] = np.round(current_bill)

        pay_share = np.where(state == 1, 1.0, rng.uniform(0.03, 0.25, size=n))
        payment = np.where(delinquency > 0, previous_bill * rng.uniform(0, 0.05, size=n),
                           np.maximum(previous_bill, 0) * pay_share)
        paid[key] = np.round(np.maximum(payment, 0))
        previous_bill = np.maximum(current_bill, 0)

    latest = np.maximum(status[periods[0]], 0)
    logit = -1.75 + 0.55 * risk + 0.75 * np.minimum(latest, 3) + 0.25 * (status[periods[1]] > 0)
    default = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(int)

    values: dict[str, np.ndarray] = {
        spec.id_column: np.arange(1, n + 1),
        "credit_limit": limit, "sex": sex, "education": education, "marital_status": marriage, "age": age,
    }
    for col in spec.by_role("monthly"):
        source = {"repayment_status": status, "bill_amount": bill, "paid_amount": paid}[col.group]
        values[col.name] = source[col.period]
    values[spec.target_column] = default
    frame = pd.DataFrame(values)[[c.name for c in spec.columns]]
    return frame


def write_source_csv(spec: DatasetSpec, path: Path, n_rows: int = 30_000, seed: int = 20251001) -> Path:
    """Write synthetic data with the source file's header layout."""
    frame = generate_frame(spec, n_rows, seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    sources = [c.source for c in spec.columns]
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        for header_index in range(spec.header_row):
            # Mirror the extra label row of the real file: blank, X1..Xn, Y.
            labels = [""] + [f"X{i}" for i in range(1, len(sources) - 1)] + ["Y"]
            writer.writerow(labels if header_index == spec.header_row - 1 else [""] * len(sources))
        writer.writerow(sources)
        for row in frame.itertuples(index=False, name=None):
            writer.writerow([int(v) if float(v).is_integer() else v for v in row])
    return path
