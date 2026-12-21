"""Synthetic files in the layouts of two well-known public credit datasets, for tests.
Values are generated; they describe no real borrowers."""

from __future__ import annotations

import numpy as np
import pandas as pd


def credit_risk_frame(n: int = 4000, seed: int = 3) -> pd.DataFrame:
    """Layout of the Kaggle 'Credit Risk Dataset' (person_*, loan_*, loan_status 0/1)."""
    rng = np.random.default_rng(seed)
    grade = rng.choice(list("ABCDEFG"), n, p=[.3, .3, .2, .11, .05, .03, .01])
    income = np.round(rng.lognormal(10.9, 0.5, n), -2)
    amount = np.round(rng.uniform(500, 35000, n), -2)
    rate = np.round(7 + 2.2 * (np.array([ord(g) - 65 for g in grade])) + rng.normal(0, 1, n), 2)
    rate[rng.uniform(size=n) < 0.09] = np.nan
    emp = rng.integers(0, 30, n).astype(float)
    emp[rng.uniform(size=n) < 0.03] = np.nan
    lti = amount / income
    logit = -2.4 + 0.45 * (np.array([ord(g) - 65 for g in grade])) + 4.0 * lti - 0.02 * np.nan_to_num(emp)
    status = (rng.uniform(size=n) < 1 / (1 + np.exp(-logit))).astype(int)
    return pd.DataFrame({
        "person_age": rng.integers(20, 70, n),
        "person_income": income,
        "person_home_ownership": rng.choice(["RENT", "OWN", "MORTGAGE", "OTHER"], n, p=[.5, .08, .4, .02]),
        "person_emp_length": emp,
        "loan_intent": rng.choice(["PERSONAL", "EDUCATION", "MEDICAL", "VENTURE", "HOMEIMPROVEMENT",
                                   "DEBTCONSOLIDATION"], n),
        "loan_grade": grade,
        "loan_amnt": amount,
        "loan_int_rate": rate,
        "loan_status": status,
        "loan_percent_income": np.round(lti, 2),
        "cb_person_default_on_file": rng.choice(["Y", "N"], n, p=[.18, .82]),
        "cb_person_cred_hist_length": rng.integers(2, 30, n),
    })


def lending_frame(n: int = 3000, seed: int = 5) -> pd.DataFrame:
    """Layout like Lending Club extracts: text outcome with an unknown-outcome value, a date,
    an ID, and a column recorded after the outcome."""
    rng = np.random.default_rng(seed)
    grade = rng.choice(list("ABCDE"), n)
    bad = rng.uniform(size=n) < (0.08 + 0.05 * np.array([ord(g) - 65 for g in grade]))
    status = np.where(bad, "Charged Off", "Fully Paid").astype(object)
    status[rng.uniform(size=n) < 0.1] = "Current"
    months = pd.period_range("2016-01", periods=24, freq="M").astype(str)
    return pd.DataFrame({
        "id": np.arange(100001, 100001 + n),
        "loan_amnt": np.round(rng.uniform(1000, 40000, n), -2),
        "grade": grade,
        "annual_inc": np.round(rng.lognormal(11, 0.5, n), -2),
        "issue_d": rng.choice(months, n),
        "dti": np.round(rng.uniform(0, 40, n), 2),
        "loan_status": status,
        "total_rec_prncp": np.round(rng.uniform(0, 40000, n), 2),
    })
